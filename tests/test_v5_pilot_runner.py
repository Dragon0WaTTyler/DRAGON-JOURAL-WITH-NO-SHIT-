from pathlib import Path
from io import BytesIO
import json
import socket

import pytest

from dragon.deep_research import create_lead, load_deep_research_config, start_research_job
from dragon.deep_research_executor import create_research_action
from dragon.pilot_evidence import PilotEvidenceError
from dragon.pilot_runner import PilotRun, PilotRunError, replay_pilot, verify_pilot_manifest
from dragon.pilot_origin import record_origin_review
from dragon.pilot_cli import main as pilot_cli
from dragon.provider_targeting import build_research_targeting
from dragon.providers import SECTION_HEADINGS
from dragon.source_coverage import load_source_coverage
from dragon.pilot_transport import HopResponse
from reportlab.pdfgen import canvas


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("network forbidden")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr("dragon.pilot_runner._common_dir", lambda _: tmp_path)


def test_runner_records_incomplete_attempt_and_replay_detects_corruption(tmp_path, capsys):
    run = PilotRun(Path.cwd(), "SYNTHETIC-OFFLINE-APPROVAL")
    run._transport._dispatch = lambda *_: HopResponse(200, "application/json", "identity",
        b'{"description":"The public authority published a substantive institutional notice for residents."}')
    config = load_deep_research_config(Path("config/deep-research.yaml"))
    lead = create_lead(desk="service", topic="Institutional notice for residents",
        discovery_source={"url": "https://hcp.ma/"}, observed_at="2099-01-02T07:00:00Z",
        reason_interesting="offline fixture", geography=["Meknes"])
    job = start_research_job(lead, config, budget_class="STANDARD")
    action = create_research_action(job, job["branches"][0], action_type="FETCH_URL", target="https://hcp.ma/notice",
        query_strategy={"query": "Institutional notice for residents", "intent": "OFFLINE", "variant": "EXACT",
                        "requested_claim": {"text": "The public authority published a substantive institutional notice for residents"}})
    result = run.run(rounds=[{"job": job, "actions": [action]}], config=config,
        packet={"sources": [], "sections": []}, coverage={}, readiness={"coverage_rules": []})
    assert result["status"] == "ACQUISITION_FINISHED_NOT_ACCEPTED", (Path(result["root"]) / "outputs.json").read_text(encoding="utf-8")
    manifest = verify_pilot_manifest(Path(result["root"]), result["manifest_sha256"])
    assert len(manifest["records"]) == 1
    assert pilot_cli(["verify", "--root", result["root"], "--manifest-sha256", result["manifest_sha256"]]) == 0
    assert json.loads(capsys.readouterr().out)["identity"]["pilot_id"] == run.id
    assert len(run.ledger.entries()) == 1
    with pytest.raises(PilotRunError, match="PILOT_APPROVAL_ALREADY_USED"):
        PilotRun(Path.cwd(), "SYNTHETIC-OFFLINE-APPROVAL")
    replay = replay_pilot(Path(result["root"]), result["manifest_sha256"])
    assert replay["finality_state"] == "NOT_RUN_MISSING_TRUTHFUL_INPUTS"
    assert len(run.ledger.entries()) == 1
    with pytest.raises(PilotRunError, match="PILOT_ALREADY_STARTED"):
        run.run(rounds=[], config=config, packet={}, coverage={}, readiness={})
    capture = run.ledger.captures()[0]
    (run.store.root / (capture[1] + ".body")).write_bytes(b"tampered")
    with pytest.raises(PilotEvidenceError):
        verify_pilot_manifest(Path(result["root"]), result["manifest_sha256"])


def test_run_requires_recorded_approval_reference(tmp_path):
    with pytest.raises(PilotRunError, match="APPROVAL_REQUIRED"):
        PilotRun(Path.cwd(), "")
    assert list(tmp_path.iterdir()) == []


def test_runner_records_policy_stop_and_does_not_send_redirect():
    run = PilotRun(Path.cwd(), "SYNTHETIC-STOP-APPROVAL")
    requests = []
    def dispatch(url, *_):
        requests.append(url)
        return HopResponse(302, "text/html", "identity", b"redirect", "https://evil.example/")
    run._transport._dispatch = dispatch
    config = load_deep_research_config(Path("config/deep-research.yaml"))
    lead = create_lead(desk="service", topic="Public notice", discovery_source={"url": "https://hcp.ma/"},
        observed_at="2099-01-02T07:00:00Z", reason_interesting="offline fixture", geography=["Meknes"])
    job = start_research_job(lead, config, budget_class="STANDARD")
    action = create_research_action(job, job["branches"][0], action_type="FETCH_URL", target="https://hcp.ma/notice",
        query_strategy={"query": "Public notice", "intent": "OFFLINE", "variant": "EXACT"})
    result = run.run(rounds=[{"job": job, "actions": [action]}], config=config,
        packet={"sources": [], "sections": []}, coverage={}, readiness={"coverage_rules": []})
    assert result["status"] == "STOPPED"
    assert requests == ["https://hcp.ma/notice"]
    assert len(run.ledger.entries()) == 1
    assert verify_pilot_manifest(run.root, result["manifest_sha256"])["status"] == "STOPPED"


def test_runner_continues_other_lane_after_source_local_403(tmp_path):
    run = PilotRun(Path.cwd(), "SYNTHETIC-SOURCE-ISOLATION")
    calls = []
    def dispatch(url, *_):
        calls.append(url)
        if "reuters.com" in url:
            return HopResponse(403, "text/html", "identity", b"restricted")
        return HopResponse(200, "application/json", "identity",
                           b'{"description":"The public service office posted an official dated notice for applicants."}')
    run._transport._dispatch = dispatch
    config = load_deep_research_config(Path("config/deep-research.yaml"))
    rounds = []
    for desk, topic, url in [
        ("investigations", "Accountability report", "https://reuters.com/story"),
        ("service", "Service notice", "https://hcp.ma/service-notice"),
    ]:
        lead = create_lead(desk=desk, topic=topic, discovery_source={"url": url},
            observed_at="2099-01-02T07:00:00Z", reason_interesting="bounded offline isolation test", geography=["Morocco"])
        job = start_research_job(lead, config, budget_class="STANDARD")
        action = create_research_action(job, job["branches"][0], action_type="FETCH_URL", target=url,
            query_strategy={"query": topic, "intent": "OFFLINE", "variant": "EXACT"})
        action["discovery_only"] = True
        rounds.append({"job": job, "actions": [action]})
    result = run.run(rounds=rounds, config=config, packet={"sources": [], "sections": []},
        coverage={}, readiness={"coverage_rules": []})
    output = json.loads((run.root / "outputs.json").read_bytes())
    assert result["status"] == "ACQUISITION_FINISHED_NOT_ACCEPTED"
    assert calls == ["https://reuters.com/story", "https://hcp.ma/service-notice"]
    assert len(output["executions"]) == 2
    assert output["source_failures"][0]["reason"] == "HTTP_403_SOURCE_BLOCKED"
    assert len(run.ledger.entries()) == len(run.ledger.captures()) == 2
    assert run._transport.stop_reason is None
    manifest = verify_pilot_manifest(run.root, result["manifest_sha256"])
    denied = next(json.loads(path.read_bytes())["raw"] for path in run.records.glob("*.json")
                  if "reuters.com" in str(json.loads(path.read_bytes())["action"].get("target")))
    assert denied["pilot_response_capsule"]["artifact_id"]
    assert "pilot_capsule" not in denied
    assert manifest["status"] == "ACQUISITION_FINISHED_NOT_ACCEPTED"


def test_runner_and_replay_promote_bound_primary_pdf_through_native_round():
    title = "Audit Authority published Meknes procurement audit report"
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.setTitle(title)
    pdf.setAuthor("Audit Authority")
    for index, line in enumerate(["Date de publication: 2 janvier 2099", title,
                                 "The report documents procurement oversight and audit findings in Meknes."]):
        pdf.drawString(40, 760 - index * 20, line)
    pdf.save()
    run = PilotRun(Path.cwd(), "SYNTHETIC-PRIMARY-APPROVAL")
    run._transport._dispatch = lambda *_: HopResponse(200, "application/pdf", "identity", buffer.getvalue())
    config = load_deep_research_config(Path("config/deep-research.yaml"))
    lead = create_lead(desk="investigations", topic=title, discovery_source={"url": "https://hcp.ma/"},
        observed_at="2099-01-02T07:00:00Z", reason_interesting="offline fixture", geography=["Meknes"])
    job = start_research_job(lead, config, budget_class="STANDARD")
    route = {"url": "https://hcp.ma/", "origin": "hcp.ma", "name": "Audit Authority",
             "role": "PRIMARY", "authority_class": "PRIMARY_ORIGINAL", "discovery_only": False}
    action = create_research_action(job, job["branches"][0], action_type="FETCH_URL", target="https://hcp.ma/report.pdf",
        query_strategy={"query": title, "intent": "OFFLINE", "variant": "EXACT", "source_route": route,
                        "requested_claim": {"text": title}})
    action["event_context"] = {"entities": ["Audit Authority", "Meknes"], "event_terms": ["audit", "procurement"]}
    result = run.run(rounds=[{"job": job, "actions": [action]}], config=config,
        packet={"sources": [], "sections": []}, coverage={}, readiness={"coverage_rules": []})
    assert result["status"] == "ACQUISITION_FINISHED_NOT_ACCEPTED"
    outputs = json.loads((run.root / "outputs.json").read_bytes())
    observations = outputs["executions"][0]["observations"]
    assert any(item["validation_state"] == "VALIDATED_EVIDENCE" for item in observations)
    assert any((item.get("provenance") or {}).get("pilot_capsule") for item in observations)
    replay = replay_pilot(run.root, result["manifest_sha256"])
    replayed = json.loads(Path(replay["path"]).read_bytes())
    assert any(item["validation_state"] == "VALIDATED_EVIDENCE" for item in replayed["executions"][0]["observations"]), replayed["executions"][0]["observations"]
    assert len(run.ledger.entries()) == 1


def test_runner_can_replay_human_reviewed_independent_origin():
    title = "Audit Authority published Meknes procurement audit report"
    metadata = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": title,
                "datePublished": "2099-01-02", "publisher": {"@type": "Organization", "name": "TelQuel"}}
    news = (f'<html><head><title>{title}</title><meta name="author" content="A Reporter">'
            f'<script type="application/ld+json">{json.dumps(metadata)}</script></head><body><article>'
            f'<h1>{title}</h1><p>{title}.</p><p>Our reporter independently observed that {title}.</p>'
            + '<p>The investigation reviewed relevant local records and documents for the area.</p>' * 5
            + '</article></body></html>').encode()
    witness = b'{"description":"The public witness transcript records independent observations of the procurement audit event."}'
    run = PilotRun(Path.cwd(), "SYNTHETIC-REPORTING-APPROVAL")
    run._transport._dispatch = lambda url, *_: HopResponse(200, "text/html" if "telquel" in url else "application/json",
                                                             "identity", news if "telquel" in url else witness)
    config = load_deep_research_config(Path("config/deep-research.yaml"))
    lead = create_lead(desk="investigations", topic=title, discovery_source={"url": "https://hcp.ma/"},
        observed_at="2099-01-02T07:00:00Z", reason_interesting="offline fixture", geography=["Meknes"])
    job = start_research_job(lead, config, budget_class="STANDARD")
    route = {"url": "https://telquel.ma/", "origin": "telquel.ma", "name": "TelQuel",
             "role": "INDEPENDENT", "authority_class": "INDEPENDENT_REPORTING",
             "independent_reporting_capable": True, "discovery_only": False}
    action = create_research_action(job, job["branches"][0], action_type="FETCH_URL", target="https://telquel.ma/story",
        query_strategy={"query": title, "intent": "OFFLINE", "variant": "EXACT", "source_route": route,
                        "requested_claim": {"text": title}})
    action["event_context"] = {"entities": ["Audit Authority", "Meknes"], "event_terms": ["audit", "procurement"]}
    witness_action = create_research_action(job, job["branches"][0], action_type="FETCH_URL", target="https://hcp.ma/witness",
        query_strategy={"query": "witness transcript", "intent": "OFFLINE", "variant": "WITNESS"})
    result = run.run(rounds=[{"job": job, "actions": [action, witness_action]}], config=config,
                     packet={"sources": [], "sections": []}, coverage={}, readiness={"coverage_rules": []})
    assert result["status"] == "ACQUISITION_FINISHED_NOT_ACCEPTED"
    records = [json.loads(path.read_bytes()) for path in run.records.glob("*.json")]
    subject = next(record["raw"] for record in records if "telquel.ma" in str(record["raw"].get("canonical_url")))
    proof = next(record["raw"] for record in records if "hcp.ma/witness" in str(record["raw"].get("canonical_url")))
    review = {"decision": "INDEPENDENT_ORIGIN_SUPPORTED", "reviewer": "Editor A", "authorization_reference": "local-review-approval-1",
              "reviewed_at": "2099-01-02T12:00:00+00:00", "claim": title,
              "rationale": "The separately preserved interview transcript provides inspectable origin evidence for this claim.",
              "subject": {"reference": subject["pilot_capsule"], "passage": subject["text"].splitlines()[0], "locator": {"line": 1}},
              "origin_evidence": {"reference": proof["pilot_capsule"], "passage": proof["text"].splitlines()[0], "locator": {"line": 1}}}
    reference = record_origin_review(run.reviews, review, run.store, {"Editor A"})
    replay = replay_pilot(run.root, result["manifest_sha256"], reviews={subject["pilot_capsule"]["artifact_id"]: reference},
                          authorized_reviewers={"Editor A"})
    output = json.loads(Path(replay["path"]).read_bytes())
    assert any(item["validation_state"] == "VALIDATED_EVIDENCE" and item["source_role_resolution"]["evidence_role"] == "INDEPENDENT"
               for item in output["executions"][0]["observations"])
    assert len(run.ledger.entries()) == 2


def test_provider_free_native_finality_preserves_blocked_dispositions():
    run = PilotRun(Path.cwd(), "SYNTHETIC-FINALITY-APPROVAL")
    config = load_deep_research_config(Path("config/deep-research.yaml"))
    readiness = {"coverage_rules": [{"id": "accountability_and_service", "minimum_active": 2,
                                      "sections": ["investigations", "service"]}]}
    targeting = build_research_targeting("2099-01-02", readiness)
    packet = {"edition_date": "2099-01-02", "sources": [], "sections": []}
    coverage = load_source_coverage(Path("config/source-coverage.yaml"), {name for name, _ in SECTION_HEADINGS})
    result = run.run(rounds=[], config=config, packet=packet, coverage=coverage, readiness=readiness,
                     targeting=targeting, closed_at="2099-01-02T13:00:00+00:00")
    output = json.loads((run.root / "outputs.json").read_bytes())
    assert result["status"] == "ACQUISITION_FINISHED_NOT_ACCEPTED", output
    assert output["finality_state"] == "RECORDED_NATIVE_RESULT"
    assert {lane["state"] for lane in output["native_finality"]["lanes"].values()} == {"BLOCKED_CONTRACT_FAILURE"}
    assert len(run.ledger.entries()) == 0
