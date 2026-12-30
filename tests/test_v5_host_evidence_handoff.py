"""Offline capsules reach one provider input without gaining evidence status."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import socket

import pytest

from dragon.deep_research import create_lead, load_deep_research_config, start_research_job
from dragon.deep_research_executor import create_research_action
from dragon.host_evidence_handoff import HostEvidenceHandoff
from dragon.pilot_evidence import PilotEvidenceError
from dragon.pilot_runner import PilotRun, PilotRunError
from dragon.pilot_transport import HopResponse
from dragon.pipeline import build_stage_definitions
from dragon.providers import ProviderError
from dragon.stages import StageContext, StageFailure


@pytest.fixture
def captured(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("offline handoff attempted network access")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr("dragon.pilot_runner._common_dir", lambda _: tmp_path)
    def prepare(*, orphan=False):
        run = PilotRun(Path.cwd(), "SYNTHETIC-OFFLINE-HANDOFF-NOT-OWNER-AUTHORIZATION")
        run._transport._dispatch = lambda *_: HopResponse(200, "application/json", "identity",
            b'{"description":"The public authority published a substantive institutional notice for residents."}')
        if orphan:
            finish = run.ledger.finish
            monkeypatch.setattr(run.ledger, "finish", lambda identity, size, status, reference=None:
                                finish(identity, size, status))
        config = load_deep_research_config(Path("config/deep-research.yaml"))
        lead = create_lead(desk="service", topic="Institutional notice for residents",
            discovery_source={"url": "https://hcp.ma/"}, observed_at="2099-01-02T07:00:00Z",
            reason_interesting="explicit offline fixture")
        job = start_research_job(lead, config, budget_class="STANDARD")
        action = create_research_action(job, job["branches"][0], action_type="FETCH_URL",
            target="https://hcp.ma/notice", query_strategy={"query": "Institutional notice",
                "intent": "OFFLINE", "variant": "EXACT"})
        action["target_editorial_function"] = "SERVICE"
        result = run.run(rounds=[{"job": job, "actions": [action]}], config=config,
            packet={"edition_date": "2099-01-02", "sources": [], "sections": []},
            coverage={}, readiness={"coverage_rules": []})
        assert result["status"] == "ACQUISITION_FINISHED_NOT_ACCEPTED"
        return run, HostEvidenceHandoff(run.root, result["manifest_sha256"])
    return prepare


def test_literal_capsules_and_existing_accounting_are_preserved(captured):
    run, handoff = captured()
    value = handoff.prepare("2099-01-02")
    package = value["package"]
    assert len(package["documents"]) == 1
    item = package["documents"][0]
    assert "public authority" in item["text"]
    assert item["extraction"]["passages"][0]["locator"]
    assert item["action"]["target_editorial_function"] == "SERVICE"
    assert package["requirements"]["mandatory_lanes"] == ["ACCOUNTABILITY", "SERVICE"]
    assert package["requirements"]["research_finality"] == "NOT_ESTABLISHED"
    assert package["accounting"]["unified_production_acquisition"] == "NOT_ESTABLISHED"
    assert package["accounting"]["search_accounting"] == "UNAVAILABLE_NOT_ZERO"
    assert package["accounting"]["charged_bytes_including_unknown_reservations"] == run.ledger.entries()[0][4]
    assert "approval_reference" not in json.dumps(value)
    assert value == handoff.prepare("2099-01-02")


def test_fresh_pilot_capture_is_charged_once_to_shared_ledger(captured, tmp_path):
    from dragon.acquisition_accounting import AcquisitionLedger, acquisition_scope
    book = AcquisitionLedger(tmp_path / "fresh-accounting.sqlite3", searches=1, fetches=1,
        response_bytes=10_000, total_bytes=20_000)
    with acquisition_scope(book):
        run, handoff = captured()
    snapshot = book.snapshot()
    assert len(snapshot["transfers"]) == 1
    assert snapshot["charged_body_bytes"] == run.ledger.entries()[0][4]
    assert len(snapshot["destination_sha256"][1]) == 64
    assert handoff.prepare("2099-01-02")["package"]["accounting"]["unified_production_acquisition"] == "NOT_ESTABLISHED"


@pytest.mark.parametrize("artifact", ["body", "text.utf8", "response.json", "extraction.json"])
def test_modified_capsule_is_rejected(captured, artifact):
    run, handoff = captured()
    item = next(run.store.root.glob("*." + artifact))
    item.write_bytes(b"tampered")
    with pytest.raises((PilotEvidenceError, PilotRunError, ValueError)):
        handoff.prepare("2099-01-02")


def test_hash_valid_capsule_without_transport_accounting_is_rejected(captured):
    _, handoff = captured(orphan=True)
    with pytest.raises(PilotRunError, match="CAPTURE_UNACCOUNTED"):
        handoff.prepare("2099-01-02")


def test_wrong_edition_or_expired_analysis_is_rejected(captured, monkeypatch):
    _, handoff = captured()
    with pytest.raises(PilotRunError, match="EDITION_MISMATCH"):
        handoff.prepare("2099-01-03")
    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(timezone.utc) + timedelta(hours=2)
    monkeypatch.setattr("dragon.host_evidence_handoff.datetime", Later)
    with pytest.raises(PilotRunError, match="ANALYSIS_WINDOW_EXPIRED"):
        handoff.prepare("2099-01-02")


def test_single_pipeline_call_receives_durable_handoff_and_retains_guard(captured, tmp_path):
    _, handoff = captured()
    class Provider:
        mode = "OFFLINE_TEST_DOUBLE"
        calls = []
        def research(self, edition_date, continuity):
            self.calls.append((edition_date, continuity))
            raise ProviderError("HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED", "offline guard simulation")
    provider = Provider()
    stages = build_stage_definitions(provider, synthetic=True, continuity_context={},
                                     host_evidence_handoff=handoff)
    context = StageContext(tmp_path, "2099-01-02", tmp_path / "run", tmp_path / "edition", 1)
    next(s for s in stages if s.name == "source_monitoring").runner(context)
    with pytest.raises(StageFailure) as error:
        next(s for s in stages if s.name == "research").runner(context)
    assert error.value.code == "HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED"
    assert len(provider.calls) == 1
    output = context.run_dir / "research" / "host-evidence-handoff.json"
    assert output in error.value.outputs
    assert json.loads(output.read_text(encoding="utf-8")) == provider.calls[0][1]["host_acquired_evidence"]
    assert provider.calls[0][1]["host_acquired_evidence"]["package"]["requirements"]["research_finality"] == "NOT_ESTABLISHED"


def test_corruption_blocks_before_pipeline_provider_dispatch(captured, tmp_path):
    run, handoff = captured()
    (run.root / "requests.sqlite3").write_bytes(b"corrupt")
    class Provider:
        def research(self, *args):
            pytest.fail("corrupt input must not reach provider")
    stages = build_stage_definitions(Provider(), synthetic=True, continuity_context={},
                                     host_evidence_handoff=handoff)
    context = StageContext(tmp_path, "2099-01-02", tmp_path / "run", tmp_path / "edition", 1)
    next(s for s in stages if s.name == "source_monitoring").runner(context)
    with pytest.raises(StageFailure, match="PILOT_LEDGER_MISMATCH"):
        next(s for s in stages if s.name == "research").runner(context)


def test_handoff_cannot_be_combined_with_a_provider_seed():
    with pytest.raises(ValueError, match="SEED_CONFLICT"):
        build_stage_definitions(object(), host_evidence_handoff=HostEvidenceHandoff(Path("fixture"), "0" * 64),
                                seed_research_packet={})


def test_preparation_does_not_enable_live_pipeline():
    with pytest.raises(ValueError, match="HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED"):
        build_stage_definitions(object(), host_evidence_handoff=HostEvidenceHandoff(Path("fixture"), "0" * 64))


def test_handoff_survives_native_payload_and_normal_one_shot_boundary(captured, tmp_path):
    """Normal payload/capture path, with an offline delegate and no CLI launch."""
    from dragon.acquisition_accounting import AcquisitionLedger, acquisition_scope
    from dragon.provider_research_acceptance import OneShotProviderResearch
    from dragon.providers import LocalCommandEditorialProvider, SECTION_HEADINGS
    _, handoff = captured()
    package = handoff.prepare("2099-01-02")
    supplied = {"host_acquired_evidence": package}
    seen = []
    class OfflineDelegate:
        mode = "OFFLINE_TEST_DOUBLE"
        def research(self, edition_date, continuity):
            payload = LocalCommandEditorialProvider(("never-executed",)).research_payload(edition_date, continuity)
            seen.append(json.loads(json.dumps(payload)))
            # An alleged verified source must still be clamped by the real wrapper.
            packet = {"edition_date": edition_date, "sources": [{"id": "offline-source", "url": "https://hcp.ma/notice",
                "verification_status": "VALIDATED_EVIDENCE"}], "sections": []}
            (tmp_path / "provider/research.raw.json").write_text(json.dumps(packet), encoding="utf-8")
            return packet
    wrapper = OneShotProviderResearch(OfflineDelegate(), tmp_path / "provider", "OFFLINE-HANDOFF", "UTC")
    book = AcquisitionLedger(tmp_path / "accounting.sqlite3", searches=1, fetches=1, response_bytes=20, total_bytes=20)
    with acquisition_scope(book):
        result = wrapper.research("2099-01-02", supplied)
        with pytest.raises(ProviderError, match="exactly one"):
            wrapper.research("2099-01-02", supplied)
    forwarded = seen[0]["continuity"]["host_acquired_evidence"]
    assert forwarded == package and len(seen) == 1
    assert forwarded["package"]["documents"][0]["reference"] == package["package"]["documents"][0]["reference"]
    assert forwarded["package"]["requirements"]["sections"] == [s for s, _ in SECTION_HEADINGS]
    assert forwarded["package"]["requirements"]["mandatory_lanes"] == ["ACCOUNTABILITY", "SERVICE"]
    assert forwarded["package"]["requirements"]["claim_support_primary_and_independent_origin"] == "PENDING_DRAGON_VERIFICATION"
    assert result["sources"][0]["verification_status"] == "PROVIDER_REPORTED"
    assert book.snapshot()["local_provider_invocations"] == 1
