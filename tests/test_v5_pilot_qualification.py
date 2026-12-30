import json
import socket
from io import BytesIO

import pytest

from dragon.pilot_adapter import PilotResearchAdapter
from dragon.pilot_evidence import PilotEvidenceStore
from dragon.pilot_origin import OriginReviewError, record_origin_review, verify_origin_review
from dragon.pilot_qualification import qualify_pilot_evidence
from dragon.pilot_request_ledger import PilotRequestLedger
from dragon.pilot_transport import HopResponse, PilotTransport
from reportlab.pdfgen import canvas


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("network forbidden")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def setup_candidate(tmp_path, reporting_line=None):
    store = PilotEvidenceStore(tmp_path / "capsules")
    transport = PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"), store)
    title = "Audit Authority published Meknes procurement audit report"
    metadata = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": title,
                "datePublished": "2099-01-02", "publisher": {"@type": "Organization", "name": "Medias24"}}
    body = (f'<html><head><title>{title}</title><meta name="author" content="A Reporter">'
            f'<script type="application/ld+json">{json.dumps(metadata)}</script></head><body><article>'
            f'<h1>{title}</h1><p>{title}.</p><p>{reporting_line if reporting_line is not None else "Our reporter independently observed that " + title + "."}</p>'
            + '<p>The investigation reviewed relevant local records and documents for the area.</p>' * 5
            + '</article></body></html>').encode()
    transport._dispatch = lambda *_: HopResponse(200, "text/html", "identity", body)
    action = {"action_type": "FETCH_URL", "target": "https://medias24.com/story", "timeout_seconds": 5,
              "known_event_ids": [], "requested_claim": {"text": title},
              "event_context": {"entities": ["Audit Authority", "Meknes"], "event_terms": ["audit", "procurement"]},
              "provenance_requirements": {},
              "source_route": {"url": "https://medias24.com/", "origin": "medias24.com", "name": "Medias24",
                               "role": "INDEPENDENT", "authority_class": "INDEPENDENT_REPORTING",
                               "independent_reporting_capable": True, "discovery_only": False}}
    result = PilotResearchAdapter(transport).execute(action)[0]
    return store, result, action


def origin_evidence(store):
    text = "Witness interview transcript states the procurement findings were independently observed."
    ref = store.capture(body=text.encode(), requested_url="https://hcp.ma/witness", final_url="https://hcp.ma/witness",
        redirects=[], retrieved_at="2099-01-02T12:00:00+00:00", content_type="text/plain", status=200)
    return store.bind_extraction(ref, text=text, passages=[{"text": text, "locator": {"line": 1}}]), text


def review_for(raw, action, witness, witness_text):
    subject_text = raw["text"].splitlines()[0]
    return {"decision": "INDEPENDENT_ORIGIN_SUPPORTED", "reviewer": "Editor A", "authorization_reference": "local-review-approval-1",
            "reviewed_at": "2099-01-02T12:00:00+00:00", "claim": action["requested_claim"]["text"],
            "rationale": "The separately preserved interview transcript provides inspectable origin evidence for this claim.",
            "subject": {"reference": raw["pilot_capsule"], "passage": subject_text, "locator": {"line": 1}},
            "origin_evidence": {"reference": witness, "passage": witness_text, "locator": {"line": 1}}}


def test_self_attested_reporting_never_suffices(tmp_path):
    store, raw, action = setup_candidate(tmp_path)
    decision = qualify_pilot_evidence(raw, action, store)
    assert not decision["eligible"]
    assert decision["state"] == "INDEPENDENT_ORIGIN_REVIEW_REQUIRED"
    assert decision["origin_state"] == "CLAIMED_INDEPENDENT_REPORTING"


def test_review_is_attributed_hash_bound_and_rechecked_at_qualification(tmp_path):
    store, raw, action = setup_candidate(tmp_path)
    witness, text = origin_evidence(store)
    review = review_for(raw, action, witness, text)
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    ref = record_origin_review(reviews, review, store, {"Editor A"})
    decision = qualify_pilot_evidence(raw, action, store, review_directory=reviews, review_reference=ref,
                                      authorized_reviewers={"Editor A"})
    assert decision["eligible"] and decision["origin_state"] == "HUMAN_REVIEWED_INDEPENDENT_ORIGIN"
    assert not qualify_pilot_evidence(raw, action, store, review_directory=reviews, review_reference=ref,
                                     authorized_reviewers={"Another Editor"})["eligible"]
    (store.root / (witness["artifact_id"] + ".body")).write_bytes(b"modified")
    assert not qualify_pilot_evidence(raw, action, store, review_directory=reviews, review_reference=ref,
                                     authorized_reviewers={"Editor A"})["eligible"]


def test_review_cannot_replace_normal_claim_or_artifact_checks(tmp_path):
    store, raw, action = setup_candidate(tmp_path)
    witness, text = origin_evidence(store)
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    review = review_for(raw, action, witness, text)
    with pytest.raises(OriginReviewError, match="REVIEWER_NOT_AUTHORIZED"):
        record_origin_review(reviews, review, store, set())
    ref = record_origin_review(reviews, review, store, {"Editor A"})
    action["requested_claim"] = {"text": "Audit Authority uncovered fifty billion dollars of fraud"}
    assert not qualify_pilot_evidence(raw, action, store, review_directory=reviews, review_reference=ref,
                                     authorized_reviewers={"Editor A"})["eligible"]
    (reviews / (ref["review_id"] + ".origin-review.json")).write_text("{}", encoding="utf-8")
    with pytest.raises(OriginReviewError):
        verify_origin_review(reviews, ref, store, {"Editor A"})


def test_review_can_examine_origin_without_publisher_self_attestation(tmp_path):
    store, raw, action = setup_candidate(tmp_path, "The report contains substantive local reporting.")
    witness, text = origin_evidence(store)
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    ref = record_origin_review(reviews, review_for(raw, action, witness, text), store, {"Editor A"})
    decision = qualify_pilot_evidence(raw, action, store, review_directory=reviews, review_reference=ref,
                                      authorized_reviewers={"Editor A"})
    assert not decision["eligible"]
    assert decision["origin_state"] == "HUMAN_REVIEWED_ORIGIN_NATIVE_ROLE_UNRESOLVED"
    assert decision["native_validation"]["state"] == "SOURCE_UNKNOWN"


def test_confirmed_press_release_attribution_is_not_overridden_by_review(tmp_path):
    store, raw, action = setup_candidate(tmp_path, "According to a press release, this report was published.")
    witness, text = origin_evidence(store)
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    ref = record_origin_review(reviews, review_for(raw, action, witness, text), store, {"Editor A"})
    decision = qualify_pilot_evidence(raw, action, store, review_directory=reviews, review_reference=ref,
                                      authorized_reviewers={"Editor A"})
    assert not decision["eligible"]


def test_real_extractor_primary_pdf_still_qualifies_with_bound_page(tmp_path):
    title = "Audit Authority published Meknes procurement audit report"
    output = BytesIO()
    document = canvas.Canvas(output)
    document.setTitle(title)
    document.setAuthor("Audit Authority")
    for index, line in enumerate(["Date de publication: 2 janvier 2099", title,
                                   "The report documents procurement oversight and audit findings in Meknes."]):
        document.drawString(40, 760 - index * 20, line)
    document.save()
    store = PilotEvidenceStore(tmp_path / "capsules")
    transport = PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"), store)
    transport._dispatch = lambda *_: HopResponse(200, "application/pdf", "identity", output.getvalue())
    action = {"action_type": "FETCH_URL", "target": "https://hcp.ma/report.pdf", "timeout_seconds": 5,
              "known_event_ids": [], "requested_claim": {"text": title},
              "event_context": {"entities": ["Audit Authority", "Meknes"], "event_terms": ["audit", "procurement"]},
              "provenance_requirements": {},
              "source_route": {"url": "https://hcp.ma/", "origin": "hcp.ma", "name": "Audit Authority",
                               "role": "PRIMARY", "authority_class": "PRIMARY_ORIGINAL", "discovery_only": False}}
    raw = PilotResearchAdapter(transport).execute(action)[0]
    decision = qualify_pilot_evidence(raw, action, store)
    assert decision["eligible"], decision
    assert decision["origin_state"] == "FIRST_PARTY_ARTIFACT"
    assert decision["claim_support"]["locator"]["page"] == 1
