"""Synthetic source bytes only; no historical evidence or external calls."""
import json
import hashlib
import socket
from io import BytesIO
from pathlib import Path
from datetime import datetime, timezone
from copy import deepcopy

import pytest
from reportlab.pdfgen import canvas

from dragon.deep_research import create_lead, load_deep_research_config, start_research_job
from dragon.deep_research_executor import HttpResearchAdapter, execute_research_round, apply_executor_results_to_packet, create_research_action, plan_research_actions, schedule_research_actions
from dragon.discovery import FetchResponse, fetch_and_extract_source
from dragon.institutional_navigation import extract_listing_child_links
from dragon.providers import LocalCommandEditorialProvider
from dragon.research_finality import _events, build_research_finality, validate_research_finality, apply_research_finality
from dragon.research_recovery import build_recovery_plan
from dragon.source_coverage import load_source_coverage, desk_recovery_context
from dragon.source_intelligence import build_source_intelligence
from dragon.providers import SECTION_HEADINGS
from dragon.provider_targeting import build_research_targeting


CONFIG = load_deep_research_config(Path("config/deep-research.yaml"))
DATE = "2099-01-02"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("offline acquisition fixture attempted a network or provider call")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(LocalCommandEditorialProvider, "_invoke", forbidden)
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2099, 1, 2, 12, tzinfo=timezone.utc).astimezone(tz) if tz else cls(2099, 1, 2, 12)
    monkeypatch.setattr("dragon.discovery.datetime", FixtureClock)
    monkeypatch.setattr("dragon.structured_extraction.datetime", FixtureClock)


def html(title, body, *, author=None, links="", publisher="Independent Journal", jsonld_author=False):
    metadata = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": title,
                "datePublished": DATE, "publisher": {"@type": "Organization", "name": publisher}}
    if author and jsonld_author:
        metadata["author"] = {"@type": "Person", "name": author}
    author_tag = f'<meta name="author" content="{author}">' if author and not jsonld_author else ""
    return (f'<html><head><title>{title}</title>{author_tag}<script type="application/ld+json">'
            + json.dumps(metadata) + f'</script></head><body><article><h1>{title}</h1>'
            + "".join(f"<p>{p}</p>" for p in body) + f'</article>{links}</body></html>').encode()


def pdf(title, paragraphs):
    output = BytesIO()
    document = canvas.Canvas(output)
    document.setTitle(title)
    document.setAuthor("Audit Authority")
    for i, line in enumerate(paragraphs):
        document.drawString(40, 760 - i * 20, line)
    document.save()
    return output.getvalue()


def run_case(lane="ACCOUNTABILITY", *, news_body=None, bilingual=False, french=False, reciprocal=False, via_communique=False, date_lines=None, jsonld_author=False, configured_newsroom=False, unique_listing=False, news_listing=False, cross_domain_news=False, requires_independent=False, planned=False, scheduled=False, candidate_claim=None, candidate_id="existing-event"):
    accountability = lane == "ACCOUNTABILITY"
    title = ("Audit Authority published Meknes procurement audit report" if accountability else
             "Service Authority announces Meknes registration procedure")
    if requires_independent:
        title += " on corruption complaints"
    if bilingual or french:
        title = "Audit Authority a publié le rapport d'audit n° 123 le 2099-01-02"
    requested_claim = "نشرت Audit Authority تقرير التدقيق رقم ١٢٣ بتاريخ ٢٠٩٩-٠١-٠٢" if bilingual else title
    if configured_newsroom:
        coverage = load_source_coverage(Path("config/source-coverage.yaml"), {s for s, _ in SECTION_HEADINGS})
        newsroom_route = next(r for r in desk_recovery_context(coverage, "investigations")["configured_source_routes"] if r["source_id"] == "medias24")
        news_url = "https://medias24.com/synthetic-offline-fixture"
        newsroom_name = newsroom_route["name"]
    else:
        news_url = "https://journal.example/audit" if accountability else "https://journal.example/service"
        newsroom_name = "Independent Journal"
        newsroom_route = {"url": "https://journal.example/", "origin": "journal.example", "name": newsroom_name, "role": "INDEPENDENT", "authority_class": "INDEPENDENT_REPORTING", "independent_reporting_capable": True, "discovery_only": False}
    if cross_domain_news:
        news_url = "https://other.example/audit"
    listing_link = "../communiques/meknes-2099" if via_communique else "../reports/meknes-2099.pdf"
    listing = html("Audit publications", ["Find official publications and current audit reports on this institutional directory. " * 4],
                   links=f'<a href="{listing_link}">Meknes procurement audit report 2099-01-02</a>', publisher="Audit Authority")
    document = pdf(title, (date_lines if date_lines is not None else ["Date de publication: 2 janvier 2099"]) + [title,
                           "Audit Authority published Meknes procurement audit report with findings and recommendations.",
                           "The report documents procurement oversight and the authority's audit findings in Meknes."])
    default_news = ([] if requires_independent else [title + "."]) + ["Our reporter independently observed that " + title + ".",
                        "The investigation reviewed relevant records for the area. " * 4]
    news = html(title, news_body or default_news, author="A Reporter", jsonld_author=jsonld_author, publisher=newsroom_name,
                links='<a href="https://service.example/notices/registration-2099">source</a>' if reciprocal else "")
    service_detail = html(title, [title + ".", "Service Authority announces registration for eligible applicants in Meknes. Applications are open until 2099-01-20. " * 4], publisher="Service Authority",
                          links=f'<a href="{news_url}">source</a>' if reciprocal else "")
    content = {"https://audit.example/news/": ("text/html", listing),
               "https://audit.example/reports/meknes-2099.pdf": ("application/pdf", document),
               "https://audit.example/communiques/meknes-2099": ("text/html", html(title, [title + ".", "Audit Authority published the procurement audit report and oversight findings for Meknes. " * 4], publisher="Audit Authority", links='<a href="../reports/meknes-2099.pdf">Full audit report PDF</a>')),
               news_url: ("text/html", news),
               "https://service.example/news/": ("text/html", html("Service notices", ["Find current service registration notices and procedures. " * 5], links='<a href="../notices/registration-2099">Registration procedure 2099-01-02</a>', publisher="Service Authority")),
               "https://service.example/notices/registration-2099": ("text/html", service_detail)}
    if news_listing:
        content[newsroom_route["url"]] = ("text/html", html("Latest newsroom reports", ["Browse our latest published news and investigations. " * 4],
            links=f'<a href="{news_url}">{title} 2099-01-02</a>', publisher=newsroom_name))
    calls = []
    def transport(url, timeout, maximum):
        calls.append(url)
        kind, body = content[url]
        return FetchResponse(url, 200, kind, body)
    adapter = HttpResearchAdapter()
    adapter.source_transport = transport
    desk = "investigations" if accountability else "service"
    lead = create_lead(desk=desk, topic=title, discovery_source={"url": "https://signal.example/lead"},
                       observed_at=DATE + "T07:00:00Z", reason_interesting="synthetic", geography=["Meknes"])
    job = start_research_job(lead, CONFIG, budget_class="STANDARD")
    branch = job["branches"][0]
    base = {"job_id": job["job_id"], "branch_id": branch["branch_id"], "question_id": branch["question_ids"][0],
            "desk": desk, "research_regime": "GENERAL", "query": title, "query_intent": "TEST",
            "query_variant": "EXACT", "priority_class": "P1_BREADTH", "discovery_channel": "offline-fixture",
            "known_entities": ["Audit Authority" if accountability else "Service Authority", "Meknes"], "known_event_ids": [], "already_seen_urls": [], "already_seen_origins": [],
            "budget": {"class": "STANDARD", "round": 0, "max_rounds": 2}, "timeout_seconds": 5,
            "expected_result_type": "EXTRACTED_SOURCE", "recovery_need_id": "BREADTH:accountability_and_service:" + ("1" if accountability else "2"),
            "recovery_candidate_id": None, "provenance_requirements": {"required_role": None, "must_be_distinct_event": False, "science_strict": False},
            "event_context": {"entities": ["Audit Authority" if accountability else "Service Authority", "Meknes"], "event_terms": ["audit", "procurement"] if accountability else ["registration", "procedure"], "topic_terms": [], "aliases": [], "geography": ["Meknes"], "research_date": DATE},
            "channel_fallback": None, "requested_claim": {"text": requested_claim}, "target_editorial_function": lane, "recovery_mode": "DISCOVER_NEW_EVENT_FOR_SEMANTIC_NEED"}
    origin = "audit.example" if accountability else "service.example"
    route = {"url": f"https://{origin}/news/", "origin": origin, "name": "Audit Authority" if accountability else "Service Authority", "role": "PRIMARY", "authority_class": "PRIMARY_ORIGINAL", "discovery_only": False}
    listing_id = "listing-" + lane if unique_listing else "listing"
    actions = [{**base, "action_id": listing_id, "query_fingerprint": listing_id, "action_type": "FETCH_CONFIGURED_SOURCE", "target": route["url"], "discovery_only": True, "source_route": route, "artifact_family": "AUDIT_REPORT" if accountability else None, "navigation_depth": 0},
               {**base, "action_id": "reporting-" + lane, "query_fingerprint": "reporting-" + lane, "action_type": "FETCH_URL", "target": news_url,
                "source_route": newsroom_route}]
    if configured_newsroom:
        need = {"need_id": base["recovery_need_id"], "kind": "NEED_ACCOUNTABILITY_AND_SERVICE",
                "target_editorial_function": lane, "recovery_mode": "DISCOVER_NEW_EVENT_FOR_SEMANTIC_NEED",
                "query_context": base["event_context"]}
        actions[1] = create_research_action(job, branch, action_type="FETCH_URL", target=news_url,
            recovery_need=need, query_strategy={"query": title, "intent": "OFFLINE_EXACT", "variant": "EXACT",
                                               "source_route": newsroom_route, "requested_claim": {"text": requested_claim}})
    if news_listing:
        actions[1].update(action_type="FETCH_CONFIGURED_SOURCE", target=newsroom_route["url"], discovery_only=True, navigation_depth=0)
    if planned:
        actions = []
        for kind, selected_route in (("FIND_PRIMARY_ORIGINAL_EVIDENCE", route), ("FIND_INDEPENDENT_CORROBORATION", newsroom_route)):
            planned_job = deepcopy(job)
            planned_job["recovery_needs"] = [{"need_id": base["recovery_need_id"], "kind": kind,
                "target_editorial_function": lane, "recovery_mode": "DISCOVER_NEW_EVENT_FOR_SEMANTIC_NEED",
                "max_attempts": 1, "query_context": base["event_context"],
                "search_constraints": {"configured_source_routes": [selected_route], "eligible_section_ids": [desk]},
                "event_acquisition_plan": {"target_editorial_function": lane}}]
            action = next(item for item in plan_research_actions(planned_job, CONFIG)
                          if item["action_type"] == "FETCH_CONFIGURED_SOURCE" and item.get("target") == selected_route["url"])
            assert action.get("source_route") == selected_route
            actions.append(action)
    if scheduled:
        job["recovery_needs"] = [{"need_id": "role-" + role, "kind": kind, "candidate_id": candidate_id,
            "max_attempts": 1, "query_context": base["event_context"], "publication_critical_claim": title if candidate_claim is None else candidate_claim,
            "search_constraints": {"configured_source_routes": [route, newsroom_route], "eligible_section_ids": [desk]}}
            for role, kind in (("primary", "FIND_PRIMARY_ORIGINAL_EVIDENCE"), ("independent", "FIND_INDEPENDENT_CORROBORATION"))]
        schedule = schedule_research_actions([job], CONFIG)
        actions = [item for item in schedule["actions"] if item["action_type"] == "FETCH_CONFIGURED_SOURCE"]
        assert {item["recovery_need_id"] for item in actions} == {"role-primary", "role-independent"}
    result = execute_research_round(job, adapter, CONFIG, actions=actions)
    return result, calls


@pytest.mark.parametrize("lane", ["ACCOUNTABILITY", "SERVICE"])
def test_planned_routes_reach_required_corroboration_offline(lane):
    execution, _ = run_case(lane, news_listing=True, requires_independent=True, planned=True)
    assert any(item["state"] == "EVENT_VALIDATED" and set(item["evidence_policy"]["required_roles"]) == {"PRIMARY", "INDEPENDENT"}
               for item in execution["source_packet_patch"]["event_bundles"])


def test_planned_newsroom_route_does_not_authorize_cross_domain_child():
    execution, _ = run_case(news_listing=True, cross_domain_news=True, requires_independent=True, planned=True)
    child = next(item for item in execution["observations"] if item.get("url") == "https://other.example/audit")
    assert child["source_role_resolution"]["independence_state"] != "INDEPENDENT_ORIGINAL_REPORTING"
    assert not any(item["state"] == "EVENT_VALIDATED" for item in execution["source_packet_patch"]["event_bundles"])


@pytest.mark.parametrize("lane", ["ACCOUNTABILITY", "SERVICE"])
def test_scheduled_role_recovery_updates_same_candidate_offline(lane):
    execution, _ = run_case(lane, news_listing=True, requires_independent=True, scheduled=True)
    listing_url = "https://audit.example/news/" if lane == "ACCOUNTABILITY" else "https://service.example/news/"
    listing = next(item for item in execution["observations"] if item.get("url") == listing_url)
    assert listing["verification_status"] != "VALIDATED_EVIDENCE", (listing.get("page_type"), listing.get("post_fetch_qualification"), listing.get("source_role_resolution"))
    updates = execution["source_packet_patch"]["candidate_evidence_updates"]
    assert {(item["candidate_id"], item["role"]) for item in updates} == {("existing-event", "PRIMARY"), ("existing-event", "INDEPENDENT")}
    desk = "investigations" if lane == "ACCOUNTABILITY" else "service"
    title = ("Audit Authority published Meknes procurement audit report" if lane == "ACCOUNTABILITY" else "Service Authority announces Meknes registration procedure") + " on corruption complaints"
    candidate = {"id": "existing-event", "title": "Meknes audit" if lane == "ACCOUNTABILITY" else "Meknes registration", "facts": [title], "claims": [],
                 "discovery_source_ids": [], "verification_source_ids": [], "primary_evidence_source_ids": [], "independent_evidence_source_ids": []}
    packet = {"edition_date": DATE, "sources": [], "sections": [{"section_id": desk, "status": "ACTIVE", "selected_candidate_id": candidate["id"], "candidates": [candidate], "recovery_candidates": []}]}
    patched = apply_executor_results_to_packet(packet, execution)
    updated = patched["sections"][0]["candidates"][0]
    assert updated["evidence_eligibility"]["status"] == "ELIGIBLE"
    assert len(updated["primary_evidence_source_ids"]) == len(updated["independent_evidence_source_ids"]) == 1, [(s["id"], s["url"]) for s in patched["sources"]]
    epochs = [{"execution": {"jobs": [execution]}}]
    assert _events(patched, execution["observations"], epochs)[lane]
    readiness = {"coverage_rules": [{"id": "accountability_and_service", "minimum_active": 2, "sections": ["investigations", "service"]}]}
    targeting = build_research_targeting(DATE, readiness)
    patched["hard_target_results"] = [{"target_id": "HARD:" + name, "status": "NO_QUALIFYING_CANDIDATE_FOUND",
        "search_attempts": [{"query": name, "purpose": "Synthetic initial search"}], "no_qualifying_reason": "Synthetic provider found no candidate", "candidate_matches": []}
        for name in ("ACCOUNTABILITY", "SERVICE")]
    patched["provider_response_validation"] = {"hard_targets": [{"target_id": "HARD:" + name, "target_contract_status": "PASS", "target_error": None,
        "target_disposition_effective": "NO_QUALIFYING_CANDIDATE_FOUND", "accepted_candidate_count": 0} for name in ("ACCOUNTABILITY", "SERVICE")]}
    finality_epochs = [{"epoch": 1, "state": {"jobs": []}, "execution": {"status": "EXECUTED", "jobs": [execution],
                         "round_execution_budget": {"maximum_actions_per_round": 8, "budget_increased": False}}}]
    record = build_research_finality(patched, targeting=targeting, epochs=finality_epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
    assert record["lanes"][lane]["state"] == "VALIDATED_EVENT"
    assert validate_research_finality(record, patched) == []
    assignment = next(item for item in updated["editorial_functions"] if item["function"] == lane)
    assert assignment["evidence_passages"][0]["locator"]
    assert assignment["evidence_passages"][0]["passage"]
    for alteration in ("passage", "supporting_fact", "missing_passage"):
        changed_packet = deepcopy(patched)
        function = next(item for item in changed_packet["sections"][0]["candidates"][0]["editorial_functions"] if item["function"] == lane)
        if alteration == "passage":
            function["evidence_passages"][0]["passage"] = "Fabricated source passage"
        elif alteration == "supporting_fact":
            function["supporting_event_facts"] = ["A different, unsupported event"]
        else:
            function.pop("evidence_passages")
        changed_record = build_research_finality(changed_packet, targeting=targeting, epochs=finality_epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
        assert changed_record["lanes"][lane]["state"] != "VALIDATED_EVENT", alteration
    for altered in ("headline_only", "unsupported_fact"):
        ungrounded = deepcopy(packet)
        ungrounded_candidate = ungrounded["sections"][0]["candidates"][0]
        if altered == "headline_only":
            ungrounded_candidate["title"] = title
        else:
            ungrounded_candidate["facts"] = ["An unrelated authority imposed an unreported penalty"]
        blocked = apply_executor_results_to_packet(ungrounded, execution)
        assert not _events(blocked, execution["observations"], epochs)[lane], altered
    if lane == "ACCOUNTABILITY":
        misleading = deepcopy(packet)
        misleading["sections"][0]["candidates"][0]["title"] = "Meknes registration portal"
        result = apply_executor_results_to_packet(misleading, execution)
        assert not _events(result, execution["observations"], epochs)["SERVICE"]
    corrupt = deepcopy(execution)
    for source in corrupt["source_packet_patch"]["sources"]:
        source["provenance"] = {**source["provenance"], "response_body_sha256": "0" * 64}
    blocked = apply_executor_results_to_packet(packet, corrupt)["sections"][0]["candidates"][0]
    assert not blocked.get("editorial_functions")
    replayed = apply_executor_results_to_packet(patched, execution)["sections"][0]["candidates"][0]
    for field in ("discovery_source_ids", "verification_source_ids", "primary_evidence_source_ids", "independent_evidence_source_ids"):
        assert replayed[field] == updated[field]


def test_scheduled_role_recovery_does_not_promote_cross_domain_reporter():
    execution, _ = run_case(news_listing=True, cross_domain_news=True, requires_independent=True, scheduled=True)
    assert not any(item["role"] == "INDEPENDENT" for item in execution["source_packet_patch"]["candidate_evidence_updates"])


def test_two_scheduled_recoveries_reach_combined_finality_offline():
    executions = [run_case(lane, news_listing=True, requires_independent=True, scheduled=True, candidate_id="candidate-" + lane)[0]
                  for lane in ("ACCOUNTABILITY", "SERVICE")]
    titles = ["Audit Authority published Meknes procurement audit report on corruption complaints",
              "Service Authority announces Meknes registration procedure on corruption complaints"]
    sections = []
    for lane, desk, title in zip(("ACCOUNTABILITY", "SERVICE"), ("investigations", "service"), titles):
        candidate = {"id": "candidate-" + lane, "title": "Meknes audit" if lane == "ACCOUNTABILITY" else "Meknes registration",
            "facts": [title], "claims": [], "discovery_source_ids": [], "verification_source_ids": [],
            "primary_evidence_source_ids": [], "independent_evidence_source_ids": []}
        sections.append({"section_id": desk, "status": "ACTIVE", "selected_candidate_id": candidate["id"], "candidates": [candidate], "recovery_candidates": []})
    packet = {"edition_date": DATE, "sources": [], "sections": sections,
        "hard_target_results": [{"target_id": "HARD:" + lane, "status": "NO_QUALIFYING_CANDIDATE_FOUND",
            "search_attempts": [{"query": lane, "purpose": "Synthetic initial search"}], "no_qualifying_reason": "Synthetic provider found no candidate", "candidate_matches": []}
            for lane in ("ACCOUNTABILITY", "SERVICE")],
        "provider_response_validation": {"hard_targets": [{"target_id": "HARD:" + lane, "target_contract_status": "PASS", "target_error": None,
            "target_disposition_effective": "NO_QUALIFYING_CANDIDATE_FOUND", "accepted_candidate_count": 0} for lane in ("ACCOUNTABILITY", "SERVICE")]}}
    for execution in executions:
        assert all(not (item.get("provenance") or {}).get("fixture_verification") for item in execution["observations"])
        packet = apply_executor_results_to_packet(packet, execution)
    readiness = {"coverage_rules": [{"id": "accountability_and_service", "minimum_active": 2, "sections": ["investigations", "service"]}]}
    targeting = build_research_targeting(DATE, readiness)
    epochs = [{"epoch": 1, "state": {"jobs": []}, "execution": {"status": "EXECUTED", "jobs": executions,
               "round_execution_budget": {"maximum_actions_per_round": 8, "budget_increased": False}}}]
    record = build_research_finality(packet, targeting=targeting, epochs=epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
    assert {lane: value["state"] for lane, value in record["lanes"].items()} == {"ACCOUNTABILITY": "VALIDATED_EVENT", "SERVICE": "VALIDATED_EVENT"}
    assert record["combined_event_coverage"]["count"] == 2
    assert validate_research_finality(record, packet) == []
    incomplete = deepcopy(packet)
    missing = next(section for section in incomplete["sections"] if section["section_id"] == "service")["candidates"][0]["independent_evidence_source_ids"][0]
    incomplete["sources"] = [source for source in incomplete["sources"] if source["id"] != missing]
    rebuilt = build_research_finality(incomplete, targeting=targeting, epochs=epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
    assert rebuilt["lanes"]["SERVICE"]["state"] != "VALIDATED_EVENT"
    assert rebuilt["lanes"]["ACCOUNTABILITY"]["state"] == "VALIDATED_EVENT"
    coverage = load_source_coverage(Path("config/source-coverage.yaml"), {s for s, _ in SECTION_HEADINGS})
    plan = build_recovery_plan(packet, build_source_intelligence(packet), coverage, readiness, mandatory_research_lanes=("ACCOUNTABILITY", "SERVICE"))
    assert apply_research_finality(plan, record)["article_generation_allowed"] is True


@pytest.mark.parametrize("candidate_claim", ["A different authority closed the Casablanca hospital", ""])
def test_scheduled_role_recovery_cannot_attach_unrelated_or_unscoped_evidence(candidate_claim):
    execution, _ = run_case(news_listing=True, requires_independent=True, scheduled=True, candidate_claim=candidate_claim)
    assert not execution["source_packet_patch"]["candidate_evidence_updates"]


@pytest.mark.parametrize("lane", ["ACCOUNTABILITY", "SERVICE"])
def test_offline_newsroom_listing_discovers_corroborating_article(lane):
    result, calls = run_case(lane, news_listing=True)
    article = "https://journal.example/audit" if lane == "ACCOUNTABILITY" else "https://journal.example/service"
    assert article in calls
    parent = next(item for item in result["observations"] if item.get("url") == "https://journal.example/")
    child = next(item for item in result["observations"] if item.get("url") == article)
    assert parent["post_fetch_qualification"]["first_blocking_reason"] == "NAVIGATION_ONLY"
    assert child["provenance"]["listing_parent_observation_id"] == parent["observation_id"]
    assert child["verification_status"] == "VALIDATED_EVIDENCE"
    assert child["source_role_resolution"]["independence_state"] == "INDEPENDENT_ORIGINAL_REPORTING"
    assert any(bundle.get("state") == "EVENT_VALIDATED" and {role["role"] for role in bundle["source_roles"]} == {"PRIMARY", "INDEPENDENT"}
               for bundle in result["source_packet_patch"]["event_bundles"])


def test_newsroom_listing_cannot_transfer_identity_to_another_domain():
    result, calls = run_case(news_listing=True, cross_domain_news=True)
    assert "https://other.example/audit" in calls
    child = next(item for item in result["observations"] if item.get("url") == "https://other.example/audit")
    assert child["source_role_resolution"]["independence_state"] != "INDEPENDENT_ORIGINAL_REPORTING"


def test_configured_newsroom_listing_discovers_article_offline():
    result, calls = run_case(news_listing=True, configured_newsroom=True)
    article = "https://medias24.com/synthetic-offline-fixture"
    assert article in calls
    child = next(item for item in result["observations"] if item.get("url") == article)
    assert child["provenance"]["listing_parent_observation_id"]
    assert child["verification_status"] == "VALIDATED_EVIDENCE"
    assert child["source_role_resolution"]["identity_state"] == "CONFIGURED_INDEPENDENT_NEWSROOM_DOMAIN"


@pytest.mark.parametrize("lane", ["ACCOUNTABILITY", "SERVICE"])
def test_corroboration_required_event_closes_only_with_both_roles(lane):
    execution, _ = run_case(lane, news_listing=True, requires_independent=True)
    assert any(item["state"] == "EVENT_VALIDATED" for item in execution["source_packet_patch"]["event_bundles"]), [(item.get("state"), item.get("failure_reason"), item.get("origin_overlap")) for item in execution["source_packet_patch"]["event_bundles"]]
    bundle = next(item for item in execution["source_packet_patch"]["event_bundles"] if item["state"] == "EVENT_VALIDATED")
    assert set(bundle["evidence_policy"]["required_roles"]) == {"PRIMARY", "INDEPENDENT"}
    assert {item["role"] for item in bundle["source_roles"]} >= {"PRIMARY", "INDEPENDENT"}
    title = ("Audit Authority published Meknes procurement audit report" if lane == "ACCOUNTABILITY" else
             "Service Authority announces Meknes registration procedure") + " on corruption complaints"
    missing, _ = run_case(lane, news_listing=True, requires_independent=True,
        news_body=[title + ".", "The article is based entirely on the official report.", "Public information about the issue. " * 6])
    assert not any(item["state"] == "EVENT_VALIDATED" for item in missing["source_packet_patch"]["event_bundles"])
    assert any(item.get("failure_reason") == "MISSING_INDEPENDENT" for item in missing["source_packet_patch"]["event_bundles"])


@pytest.mark.parametrize("lane, artifact", [("ACCOUNTABILITY", "https://audit.example/reports/meknes-2099.pdf"), ("SERVICE", "https://service.example/notices/registration-2099")])
def test_offline_listing_to_validated_corrob_event(lane, artifact):
    result, calls = run_case(lane)
    observations = result["observations"]
    assert artifact in calls, [(o.get("page_type"), o.get("listing_resolution_state"), o.get("listing_links")) for o in observations]
    listing = next(o for o in observations if (o.get("url") or "").endswith("/news/"))
    detail = next(o for o in observations if o.get("url") == artifact)
    assert listing["post_fetch_qualification"]["first_blocking_reason"] == "NAVIGATION_ONLY"
    assert listing["verification_status"] != "VALIDATED_EVIDENCE"
    assert detail["navigation_parent_url"] == listing["url"]
    assert detail["provenance"]["listing_parent_observation_id"] == listing["observation_id"]
    assert len(detail["provenance"]["response_body_sha256"]) == 64
    assert detail["claim_support"]["passage"]
    assert detail["observed_at"].startswith(DATE)
    assert sum(o.get("verification_status") == "VALIDATED_EVIDENCE" for o in observations) == 2, [(o.get("url"), o.get("validation_state"), (o.get("post_fetch_qualification") or {}).get("first_blocking_reason"), (o.get("source_role_resolution") or {}).get("reason"), (o.get("source_role_resolution") or {}).get("document_type")) for o in observations]
    assert len(result["source_packet_patch"]["sources"]) == 2
    stored = next(s for s in result["source_packet_patch"]["sources"] if s["id"] == detail["source_id"])
    assert stored["provenance"]["response_body_sha256"] == detail["provenance"]["response_body_sha256"]
    bundles = result["source_packet_patch"]["event_bundles"]
    assert any(b.get("state") == "EVENT_VALIDATED" for b in bundles), [(b.get("state"), b.get("failure_reason"), b.get("source_roles"), b.get("matches")) for b in bundles]
    bundle = next(b for b in bundles if b.get("state") == "EVENT_VALIDATED")
    assert {role["role"] for role in bundle["source_roles"]} == {"PRIMARY", "INDEPENDENT"}
    news = next(o for o in observations if (o.get("url") or "").startswith("https://journal.example/"))
    assert news["source_role_resolution"]["reporting_proof"]["method"] == "PUBLISHER_SELF_ATTESTED_DIRECT_REPORTING"
    assert all((o.get("post_fetch_qualification") or {}).get("state") == "ELIGIBLE_OBSERVATION" for o in observations if o.get("verification_status") == "VALIDATED_EVIDENCE")


def test_both_synthetic_lanes_reach_finality_event_count():
    accountability, _ = run_case("ACCOUNTABILITY")
    service, _ = run_case("SERVICE")
    packet = {"edition_date": DATE, "sources": [], "sections": [
        {"section_id": section, "status": "NO_NEWS", "selected_candidate_id": None, "candidates": [], "recovery_candidates": []}
        for section in ("investigations", "service")
    ]}
    coverage = load_source_coverage(Path("config/source-coverage.yaml"), {s for s, _ in SECTION_HEADINGS})
    readiness = {"coverage_rules": [{"id": "accountability_and_service", "minimum_active": 2, "sections": ["investigations", "service"]}]}
    def plan(value):
        return build_recovery_plan(value, build_source_intelligence(value), coverage, readiness, mandatory_research_lanes=("ACCOUNTABILITY", "SERVICE"))
    assert len([need for need in plan(packet)["needs"] if need["kind"] == "NEED_ACCOUNTABILITY_AND_SERVICE"]) == 2
    for execution in (accountability, service):
        packet = apply_executor_results_to_packet(packet, execution)
    assert len(packet["sources"]) == 4
    assert len({source["id"] for source in packet["sources"]}) == 4
    observations = accountability["observations"] + service["observations"]
    epochs = [{"execution": {"jobs": [accountability, service]}}]
    counts = _events(packet, observations, epochs)
    assert len(counts["ACCOUNTABILITY"]) == 1
    assert len(counts["SERVICE"]) == 1
    assert not [need for need in plan(packet)["needs"] if need["kind"] == "NEED_ACCOUNTABILITY_AND_SERVICE"]


def test_two_offline_lanes_pass_full_hash_bound_finality():
    accountability, _ = run_case("ACCOUNTABILITY", unique_listing=True, news_listing=True, requires_independent=True)
    service, _ = run_case("SERVICE", unique_listing=True, news_listing=True, requires_independent=True)
    readiness = {"coverage_rules": [{"id": "accountability_and_service", "minimum_active": 2, "sections": ["investigations", "service"]}]}
    targeting = build_research_targeting(DATE, readiness)
    packet = {"edition_date": DATE, "sources": [], "sections": [
        {"section_id": section, "status": "NO_NEWS", "selected_candidate_id": None, "candidates": [], "recovery_candidates": []}
        for section in ("investigations", "service")],
        "hard_target_results": [{"target_id": "HARD:" + lane, "status": "NO_QUALIFYING_CANDIDATE_FOUND",
            "search_attempts": [{"query": lane, "purpose": "Synthetic initial search"}],
            "no_qualifying_reason": "Synthetic provider found no candidate", "candidate_matches": []}
            for lane in ("ACCOUNTABILITY", "SERVICE")],
        "provider_response_validation": {"hard_targets": [{"target_id": "HARD:" + lane,
            "target_contract_status": "PASS", "target_error": None,
            "target_disposition_effective": "NO_QUALIFYING_CANDIDATE_FOUND", "accepted_candidate_count": 0}
            for lane in ("ACCOUNTABILITY", "SERVICE")]}}
    for execution in (accountability, service):
        assert any(item["state"] == "EVENT_VALIDATED" and set(item["evidence_policy"]["required_roles"]) == {"PRIMARY", "INDEPENDENT"}
                   for item in execution["source_packet_patch"]["event_bundles"])
        packet = apply_executor_results_to_packet(packet, execution)
    epochs = [{"epoch": 1, "state": {"jobs": []}, "execution": {"status": "EXECUTED", "jobs": [accountability, service],
               "round_execution_budget": {"maximum_actions_per_round": 8, "budget_increased": False}}}]
    record = build_research_finality(packet, targeting=targeting, epochs=epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
    assert {lane: value["state"] for lane, value in record["lanes"].items()} == {"ACCOUNTABILITY": "VALIDATED_EVENT", "SERVICE": "VALIDATED_EVENT"}, record["lanes"]
    assert record["combined_event_coverage"]["count"] == 2
    assert record["combined_research_coverage_complete"] is True
    assert validate_research_finality(record, packet) == []
    assert all(not (observation.get("provenance") or {}).get("fixture_verification")
               for execution in (accountability, service) for observation in execution["observations"]
               if observation.get("verification_status") == "VALIDATED_EVIDENCE")
    tampered = deepcopy(packet)
    missing_id = next(source["id"] for source in tampered["sources"] if source["url"].endswith(".pdf"))
    tampered["sources"] = [source for source in tampered["sources"] if source["id"] != missing_id]
    assert validate_research_finality(record, tampered)
    rebuilt = build_research_finality(tampered, targeting=targeting, epochs=epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
    assert rebuilt["combined_event_coverage"]["count"] == 1
    for change in ("source_hash", "source_url", "body_hash", "drop_body_hash", "observation_text"):
        changed_packet, changed_epochs = deepcopy(packet), deepcopy(epochs)
        source = next(item for item in changed_packet["sources"] if item["id"] == missing_id)
        observation = next(item for job in changed_epochs[0]["execution"]["jobs"] for item in job["observations"] if item.get("source_id") == missing_id)
        if change == "source_hash":
            source["content_hash"] = "0" * 64
        elif change == "source_url":
            source["url"] = "https://audit.example/other.pdf"
        elif change == "body_hash":
            source["provenance"]["response_body_sha256"] = "0" * 64
        elif change == "drop_body_hash":
            source["provenance"].pop("response_body_sha256")
        else:
            observation["extracted_text"] += " Changed."
        changed = build_research_finality(changed_packet, targeting=targeting, epochs=changed_epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
        assert changed["combined_event_coverage"]["count"] == 1, change
    mislabeled = deepcopy(packet)
    for section in mislabeled["sections"]:
        section.update(status="NO_NEWS", selected_candidate_id=None, candidates=[], recovery_candidates=[])
    bundle = next(item for item in mislabeled["event_evidence_bundles"] if item.get("target_editorial_function") == "ACCOUNTABILITY" and item.get("state") == "EVENT_VALIDATED")
    mislabeled["event_evidence_bundles"] = [bundle]
    primary = next(role for role in bundle["source_roles"] if role["role"] == "PRIMARY")
    independent = next(role for role in bundle["source_roles"] if role["role"] == "INDEPENDENT")
    primary["source_id"] = independent["source_id"]
    changed = build_research_finality(mislabeled, targeting=targeting, epochs=epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
    assert changed["lanes"]["ACCOUNTABILITY"]["state"] != "VALIDATED_EVENT"
    for change in ("observed_independence", "publisher_family", "function_source", "duplicate_unvalidated_function"):
        changed_packet, changed_epochs = deepcopy(packet), deepcopy(epochs)
        for section in changed_packet["sections"]:
            section.update(status="NO_NEWS", selected_candidate_id=None, candidates=[], recovery_candidates=[])
        bundle = next(item for item in changed_packet["event_evidence_bundles"] if item.get("target_editorial_function") == "ACCOUNTABILITY" and item.get("state") == "EVENT_VALIDATED")
        changed_packet["event_evidence_bundles"] = [bundle]
        independent = next(role for role in bundle["source_roles"] if role["role"] == "INDEPENDENT")
        if change == "observed_independence":
            for job in changed_epochs[0]["execution"]["jobs"]:
                for observation in job["observations"]:
                    if observation.get("source_id") == independent["source_id"]:
                        observation["source_role_resolution"]["independence_state"] = "INDEPENDENCE_UNRESOLVED"
        elif change == "publisher_family":
            independent["publisher_family"] = "different.example"
        elif change == "function_source":
            for function in bundle["editorial_functions"]:
                function["evidence_source_ids"] = ["missing-source"]
        else:
            function = next(item for item in bundle["editorial_functions"] if item["function"] == "ACCOUNTABILITY")
            duplicate = deepcopy(function)
            duplicate["status"] = "UNVALIDATED"
            function["evidence_source_ids"] = ["missing-source"]
            bundle["editorial_functions"].append(duplicate)
        changed = build_research_finality(changed_packet, targeting=targeting, epochs=changed_epochs, config=CONFIG, closed_at=DATE + "T13:00:00+00:00")
        assert changed["lanes"]["ACCOUNTABILITY"]["state"] != "VALIDATED_EVENT", change
    coverage = load_source_coverage(Path("config/source-coverage.yaml"), {s for s, _ in SECTION_HEADINGS})
    plan = build_recovery_plan(packet, build_source_intelligence(packet), coverage, readiness,
                               mandatory_research_lanes=("ACCOUNTABILITY", "SERVICE"))
    final_plan = apply_research_finality(plan, record)
    assert final_plan["article_generation_allowed"] is True


def test_bylined_press_release_rewrite_is_not_independent():
    title = "Audit Authority published Meknes procurement audit report"
    result, _ = run_case(news_body=[title + ".", "According to the press release, " + title + ". " * 6])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert news["verification_status"] != "VALIDATED_EVIDENCE"
    assert (news.get("source_role_resolution") or {}).get("independence_state") != "INDEPENDENT_ORIGINAL_REPORTING"


@pytest.mark.parametrize("disclosure", [
    "This article is based entirely on the official report.",
    "Cet article repose exclusivement sur le rapport officiel.",
    "يستند هذا المقال حصريا إلى التقرير الرسمي.",
])
def test_explicitly_single_source_rewrite_is_not_independent(disclosure):
    title = "Audit Authority published Meknes procurement audit report"
    result, _ = run_case(news_body=["Our reporter independently observed that " + title + ".", disclosure,
                                   "The journal examines procurement oversight and public accountability in Meknes. " * 5])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert (news.get("source_role_resolution") or {}).get("independence_state") != "INDEPENDENT_ORIGINAL_REPORTING"
    assert not any(role.get("source_id") == news.get("source_id") and role.get("role") == "INDEPENDENT"
                   for bundle in result["source_packet_patch"]["event_bundles"] for role in bundle.get("source_roles", []))


@pytest.mark.parametrize("disclosure", [
    "This article is not based entirely on the official report.",
    "Cet article ne repose pas exclusivement sur le rapport officiel.",
    "لا يستند هذا المقال حصريا إلى التقرير الرسمي.",
])
def test_negated_single_source_disclosure_is_not_treated_as_exclusive(disclosure):
    title = "Audit Authority published Meknes procurement audit report"
    result, _ = run_case(news_body=["Our reporter independently observed that " + title + ".", disclosure,
                                   "The journal examines procurement oversight and public accountability in Meknes. " * 5])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert (news.get("source_role_resolution") or {}).get("independence_state") == "INDEPENDENT_ORIGINAL_REPORTING"


def test_direct_reporting_assertion_with_negated_scope_is_not_independent():
    title = "Audit Authority published Meknes procurement audit report"
    result, _ = run_case(news_body=["Our reporter independently observed that " + title + " was not true.",
                                  "The article discusses public procurement and oversight in Meknes. " * 5])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert (news.get("source_role_resolution") or {}).get("independence_state") != "INDEPENDENT_ORIGINAL_REPORTING"


def test_french_denial_cannot_be_promoted_as_independent_support():
    claim = "Audit Authority a publié le rapport d'audit n° 123 le 2099-01-02"
    result, _ = run_case(french=True, news_body=["Il est faux que " + claim + ".",
        "Notre journaliste a observé directement que " + claim + ".",
        "Le journal examine la publication du rapport et les informations mentionnées. " * 4])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert news["verification_status"] != "VALIDATED_EVIDENCE"
    assert news["claim_support"]["support_type"] != "DIRECT_SUPPORT"


def test_copied_official_passage_blocks_cross_domain_corroboration():
    title = "Audit Authority published Meknes procurement audit report"
    copied = (title + " Audit Authority published Meknes procurement audit report with findings and recommendations. "
              "The report documents procurement oversight and the authority's audit findings in Meknes.")
    result, _ = run_case(news_body=["Our reporter independently observed that " + title + ".", copied])
    bundles = result["source_packet_patch"]["event_bundles"]
    assert any(b.get("failure_reason") == "SOURCE_ORIGIN_UNRESOLVED" and b.get("origin_overlap") for b in bundles)
    assert not any(b.get("state") == "EVENT_VALIDATED" for b in bundles)


def test_french_pdf_supports_exact_arabic_claim_via_production_qualification():
    result, _ = run_case(bilingual=True)
    item = next(o for o in result["observations"] if str(o.get("url") or "").endswith(".pdf"))
    support = item["claim_support"]
    assert support["support_type"] == "DIRECT_SUPPORT"
    assert support["grounding"]["method"] == "CLOSED_BILINGUAL_GRAMMAR_V1"
    assert support["locator"]["page"] == 1
    assert item["verification_status"] == "VALIDATED_EVIDENCE"
    assert (item["post_fetch_qualification"] or {})["state"] == "ELIGIBLE_OBSERVATION"


def test_arabic_reporter_and_french_pdf_corroborate_the_same_claim():
    claim = "نشرت Audit Authority تقرير التدقيق رقم ١٢٣ بتاريخ ٢٠٩٩-٠١-٠٢"
    result, _ = run_case(bilingual=True, news_body=[
        "Audit Authority a publié le rapport d'audit n° 123 le 2099-01-02.",
        "لاحظ مراسلنا مباشرة أن " + claim + ".",
        "تفاصيل التقرير ونتائج التدقيق في المشتريات العمومية موضحة في هذا الخبر. " * 4,
    ])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert news["verification_status"] == "VALIDATED_EVIDENCE", (news["validation_state"], news["post_fetch_qualification"], news["source_role_resolution"])
    assert news["claim_support"]["support_type"] == "DIRECT_SUPPORT"
    assert news["source_role_resolution"]["reporting_proof"]["language"] == "ar"
    bundle = next(b for b in result["source_packet_patch"]["event_bundles"] if b["state"] == "EVENT_VALIDATED")
    assert {role["role"] for role in bundle["source_roles"]} == {"PRIMARY", "INDEPENDENT"}


def test_configured_newsroom_route_reaches_independent_qualification_offline():
    result, calls = run_case(configured_newsroom=True)
    assert "https://medias24.com/synthetic-offline-fixture" in calls
    action = next(a for a in result["actions"] if a.get("target") == "https://medias24.com/synthetic-offline-fixture")
    assert action["source_route"]["source_id"] == "medias24"
    assert action["source_route"]["independent_reporting_capable"] is True
    news = next(o for o in result["observations"] if o.get("url") == "https://medias24.com/synthetic-offline-fixture")
    assert news["verification_status"] == "VALIDATED_EVIDENCE"
    assert news["source_role_resolution"]["independence_state"] == "INDEPENDENT_ORIGINAL_REPORTING"
    assert news["source_role_resolution"]["identity_state"] == "CONFIGURED_INDEPENDENT_NEWSROOM_DOMAIN"


def test_french_reporter_and_french_pdf_corroborate_the_same_claim():
    claim = "Audit Authority a publié le rapport d'audit n° 123 le 2099-01-02"
    result, _ = run_case(french=True, jsonld_author=True, news_body=[claim + ".", "Notre journaliste a observé directement que " + claim + ".",
                                                "Les vérifications portent sur la publication du rapport d'audit et son numéro. " * 4])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert news["verification_status"] == "VALIDATED_EVIDENCE", (news["validation_state"], news["post_fetch_qualification"], news["source_role_resolution"])
    assert news["source_role_resolution"]["reporting_proof"]["language"] == "fr"
    bundle = next(b for b in result["source_packet_patch"]["event_bundles"] if b["state"] == "EVENT_VALIDATED")
    assert {role["role"] for role in bundle["source_roles"]} == {"PRIMARY", "INDEPENDENT"}


@pytest.mark.parametrize("credit", ["Selon un communiqué", "نقلا عن بلاغ", "MAP"])
def test_independent_claim_with_wire_or_release_credit_is_not_promoted(credit):
    title = "Audit Authority published Meknes procurement audit report"
    result, _ = run_case(news_body=["Our reporter independently observed that " + title + ".", credit,
                                   "Public procurement oversight in Meknes remains the subject of the report. " * 5])
    news = next(o for o in result["observations"] if o.get("url") == "https://journal.example/audit")
    assert news["verification_status"] != "VALIDATED_EVIDENCE"
    assert (news.get("source_role_resolution") or {}).get("independence_state") != "INDEPENDENT_ORIGINAL_REPORTING"


def test_reciprocal_artifact_links_block_origin_resolution_in_bundle():
    result, _ = run_case("SERVICE", reciprocal=True)
    bundles = result["source_packet_patch"]["event_bundles"]
    assert any(any(edge["signal"] == "RECIPROCAL_EXACT_PAGE_LINKS" for edge in b.get("origin_overlap", [])) for b in bundles)
    assert not any(b.get("state") == "EVENT_VALIDATED" for b in bundles)


def test_redirected_listing_resolves_relative_links_from_final_url():
    body = html("Audit publications", ["Browse the official reports and audit publications available from this authority. " * 5],
                links='<a href="../reports/audit-2099.pdf">Meknes audit report 2099-01-02</a>')
    page = fetch_and_extract_source("https://audit.example/landing", transport=lambda *_: FetchResponse("https://audit.example/news/index", 200, "text/html", body, redirect_count=1))
    links = extract_listing_child_links(page, semantic_target="ACCOUNTABILITY", edition_date=DATE, expected_artifact_family="AUDIT_REPORT")
    assert page["transport"]["requested_url"] == "https://audit.example/landing"
    assert page["transport"]["final_url"] == "https://audit.example/news/index"
    assert page["response_body_sha256"] == hashlib.sha256(body).hexdigest()
    assert links[0]["url"] == "https://audit.example/reports/audit-2099.pdf"
    assert links[0]["parent_url"] == "https://audit.example/news/index"


def test_listing_communique_then_linked_pdf_is_bounded_and_provenanced():
    result, calls = run_case(via_communique=True)
    assert calls.index("https://audit.example/communiques/meknes-2099") < calls.index("https://audit.example/reports/meknes-2099.pdf")
    listing = next(o for o in result["observations"] if o.get("url") == "https://audit.example/news/")
    page = next(o for o in result["observations"] if o.get("url") == "https://audit.example/communiques/meknes-2099")
    pdf_observation = next(o for o in result["observations"] if o.get("url") == "https://audit.example/reports/meknes-2099.pdf")
    assert page["provenance"]["listing_parent_observation_id"] == listing["observation_id"]
    assert pdf_observation["provenance"]["originating_observation_id"] == page["observation_id"]
    assert pdf_observation["verification_status"] == "VALIDATED_EVIDENCE"
    assert result["budget_consumed"]["lead_followups"] <= CONFIG["executor"]["lead_followup_limits"]["STANDARD"]["total"]


@pytest.mark.parametrize("date_lines", [[], ["Date de publication: 2 janvier 2099", "Date de publication: 3 janvier 2099"]])
def test_pdf_without_unambiguous_publication_date_never_enters_source_patch(date_lines):
    result, _ = run_case(date_lines=date_lines)
    item = next(o for o in result["observations"] if str(o.get("url") or "").endswith(".pdf"))
    assert item["post_fetch_qualification"]["state"] == "QUALIFICATION_BLOCKED"
    assert item["source_id"] not in {source["id"] for source in result["source_packet_patch"]["sources"]}
    assert not any(b.get("state") == "EVENT_VALIDATED" for b in result["source_packet_patch"]["event_bundles"])
