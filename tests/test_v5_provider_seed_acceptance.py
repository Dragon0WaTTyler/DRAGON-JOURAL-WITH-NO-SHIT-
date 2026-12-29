"""Regression coverage for provider seed research entering the V5 pipeline."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

import dragon_provider_check
from dragon.provider_acceptance import (
    OfflineReplayResearchAdapter,
    build_provider_seed_orchestrator,
)
from dragon.deep_research_executor import FixtureResearchAdapter
from dragon.pipeline import _aggregate_research_epoch_execution, build_stage_definitions
from dragon.providers import LocalCommandEditorialProvider, ProviderError, SECTION_HEADINGS
from dragon.state import sha256_file


ROOT = Path(__file__).resolve().parents[1]
DATE = "2099-12-29"


class NoArticleProvider:
    mode = "production"
    available = True

    def __init__(self) -> None:
        self.article_calls = 0

    def articles(self, research: dict) -> list[dict]:
        self.article_calls += 1
        raise AssertionError("article provider must not run before post-recovery readiness")


def test_yield_telemetry_aggregates_bounded_epoch_one_jobs_without_mutating_checkpoints() -> None:
    epoch0 = {"status": "EXECUTED", "jobs": [{"job_id": "E0", "actions": [{"action_id": "A0"}]}]}
    epoch1 = {"status": "EXECUTED", "jobs": [{"job_id": "E1", "actions": [{"action_id": "A1"}, {"action_id": "A2"}]}]}

    aggregate = _aggregate_research_epoch_execution(epoch0, epoch1)

    assert [job["job_id"] for job in aggregate["jobs"]] == ["E0", "E1"]
    assert [action["action_id"] for action in aggregate["actions_planned"]] == ["A0", "A1", "A2"]
    assert aggregate["recovery_epochs"] == {
        "epoch_0": {"jobs": 1, "actions": 1},
        "epoch_1": {"jobs": 1, "actions": 2},
    }
    assert epoch0["jobs"][0]["job_id"] == "E0"
    assert "actions_planned" not in epoch0


def _source(identifier: str, source_type: str, origin: str) -> dict:
    return {
        "id": identifier,
        "url": f"https://{origin}/{identifier}",
        "publisher": origin,
        "publication_date": DATE,
        "accessed_at": f"{DATE}T07:00:00+00:00",
        "source_type": source_type,
        "claim_supported": f"Support from {identifier}",
        "doi": None,
        "publication_status": "news",
        "full_text_status": "NOT_APPLICABLE",
        "methods_read": False,
        "limitations_read": False,
        "science_metadata": None,
    }


def _candidate(identifier: str, primary: str, independent: str, rank: int) -> dict:
    return {
        "id": identifier,
        "rank": rank,
        "title": f"Distinct event {identifier}",
        "discovery_source_ids": [primary, independent],
        "verification_source_ids": [primary, independent],
        "primary_evidence_source_ids": [primary],
        "independent_evidence_source_ids": [independent],
        "facts": [f"Fact for {identifier}"],
        "claims": [],
        "unknowns": [],
        "disputed_points": [],
        "evidence_eligibility": {"status": "ELIGIBLE", "issues": []},
    }


def _nine_section_seed() -> dict:
    active = {
        "front", "siyasa_dawla", "iqtisad_flous", "mojtama3", "ta3lim",
        "sport", "culture", "opinion", "service",
    }
    sources: list[dict] = []
    sections: list[dict] = []
    for index, (section_id, _heading) in enumerate(SECTION_HEADINGS):
        if section_id not in active:
            sections.append({
                "section_id": section_id,
                "status": "NO_NEWS",
                "candidates": [],
                "selected_candidate_id": None,
                "selection_reason": None,
                "no_news_reason": "لا توجد مادة مكتملة الأدلة لهذا القسم في حزمة البذور.",
                "fallback_action": "DOSSIER_FOLLOW_UP",
            })
            continue
        primary, independent = f"p{index}", f"i{index}"
        sources.extend([
            _source(primary, "official", f"official-{index}.example"),
            _source(independent, "independent", f"news-{index}.example"),
        ])
        first = _candidate(f"{section_id}-1", primary, independent, 1)
        second = _candidate(f"{section_id}-2", primary, independent, 2)
        if section_id == "siyasa_dawla":
            first.update({
                "title": "Audit authority publishes a procurement finding",
                "facts": ["The public audit authority completed an inspection of a municipal procurement contract."],
                "editorial_functions": [{
                    "function": "ACCOUNTABILITY", "status": "VALIDATED",
                    "reason": "Concrete audit mechanism tied to public power.",
                    "supporting_event_facts": ["The authority completed an audit inspection."],
                    "evidence_source_ids": [primary, independent],
                    "classifier_version": "editorial-functions-v1",
                }],
            })
        elif section_id == "service":
            first.update({
                "title": "University registration deadline",
                "facts": ["Applicants must register before the stated deadline through the published procedure."],
                "editorial_functions": [{
                    "function": name, "status": "VALIDATED",
                    "reason": "Verified actionable reader procedure.",
                    "supporting_event_facts": ["Applicants must register before the deadline."],
                    "evidence_source_ids": [primary, independent],
                    "classifier_version": "editorial-functions-v1",
                } for name in ("SERVICE", "READER_VALUE")],
            })
        sections.append({
            "section_id": section_id,
            "status": "ACTIVE",
            "candidates": [first, second],
            "selected_candidate_id": first["id"],
            "selection_reason": "اختيار بذرة موثق لاختبار الاسترداد قبل التحرير.",
            "no_news_reason": None,
            "fallback_action": None,
        })
    return {"edition_date": DATE, "sources": sources, "sections": sections}


def test_malformed_provider_seed_fails_structural_gate_without_articles() -> None:
    provider = LocalCommandEditorialProvider(command=("unused",))
    with pytest.raises(ProviderError) as caught:
        provider.normalize_research_packet(DATE, {"edition_date": DATE, "sources": []})
    assert caught.value.code == "RESEARCH_PACKET_INVALID"


def test_provider_selected_and_local_eligibility_are_reported_separately() -> None:
    seed = _nine_section_seed()
    for section in seed["sections"]:
        for candidate in section["candidates"]:
            candidate.pop("evidence_eligibility")
    counts = dragon_provider_check._research_counts(seed)
    assert counts["provider_selected_sections"] == 9
    assert counts["pre_recovery_candidate_count"] == 18
    assert counts["pre_recovery_evidence_eligible_candidates"] == 0


def test_provider_seed_run_requires_immutable_attempt_identity(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="PROVIDER_SOURCE_ATTEMPT_ID_REQUIRED"):
        build_provider_seed_orchestrator(
            root=tmp_path,
            edition_date=DATE,
            provider=NoArticleProvider(),
            normalized_packet={},
            raw_packet_path=tmp_path / "research.raw.json",
            raw_packet_sha256="0" * 64,
            mode="OFFLINE_REPLAY",
            source_attempt_id=" ",
        )


def test_incomplete_seed_executes_deep_research_before_final_insufficiency() -> None:
    raw_dir = ROOT / "tmp" / "provider-seed-acceptance-test"
    date_dir = ROOT / "daily-runs" / DATE
    shutil.rmtree(date_dir, ignore_errors=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / "research.raw.json"
    seed = _nine_section_seed()
    raw_path.write_text(json.dumps(seed, ensure_ascii=False), encoding="utf-8")
    delegate = NoArticleProvider()
    try:
        orchestrator = build_provider_seed_orchestrator(
            root=ROOT,
            edition_date=DATE,
            provider=delegate,
            normalized_packet=seed,
            raw_packet_path=raw_path,
            raw_packet_sha256=sha256_file(raw_path),
            mode="OFFLINE_REPLAY",
            source_attempt_id="test-provider-seed",
            research_adapter=OfflineReplayResearchAdapter(),
            offline_replay=True,
        )
        state = orchestrator.run()
        run_dir = orchestrator.store.run_dir
        deep = json.loads((run_dir / "deep-research" / "state.json").read_text(encoding="utf-8"))
        execution = json.loads((run_dir / "deep-research" / "execution-report.json").read_text(encoding="utf-8"))
        recovery = json.loads((run_dir / "research-recovery" / "plan.json").read_text(encoding="utf-8"))
        assert state["stages"]["research"]["status"] == "COMPLETE"
        assert state["stages"]["deep_research"]["status"] == "COMPLETE"
        assert state["stages"]["deep_research_execution"]["status"] == "COMPLETE"
        # A single global round no longer marks a recovery attempt exhausted
        # after one query; the remaining ladder stays honestly open.
        assert state["stages"]["research_recovery"]["error_code"] == "RESEARCH_RECOVERY_REQUIRED"
        assert sum(len(job["question_tree"]) for job in deep["jobs"]) > 0
        assert sum(len(job["branches"]) for job in deep["jobs"]) > 0
        assert sum(len(job["actions"]) for job in execution["jobs"]) > 0
        assert sum(len(job["observations"]) for job in execution["jobs"]) > 0
        assert recovery["distinct_event_count"] == 9
        assert recovery["status"] == "RECOVERY_REQUIRED"
        assert state["execution_mode"] == "START_FRESH_RUN"
        assert state["run_id"] == orchestrator.store.run_id
        assert run_dir.parent.name == "runs"
        assert delegate.article_calls == 0
    finally:
        shutil.rmtree(raw_dir, ignore_errors=True)
        shutil.rmtree(date_dir, ignore_errors=True)


@pytest.mark.parametrize("listing_plan", [False, True])
def test_nine_section_seed_becomes_ready_only_through_fixture_retrieval_and_recovery(
    tmp_path: Path, monkeypatch, listing_plan: bool,
) -> None:
    import dragon.deep_research_executor as executor
    from dragon.stages import StageFailure

    if listing_plan:
        # Isolate three real listing strategies. The normal scheduler, shared
        # round ceiling, child dispatch and qualification still run unchanged.
        plan = executor.plan_research_actions

        def listings(*args, **kwargs):
            return [a for a in plan(*args, **kwargs) if a.get("recovery_candidate_id")
                    and a["action_type"] == "FETCH_CONFIGURED_SOURCE"]

        monkeypatch.setattr(executor, "plan_research_actions", listings)
    seed = _nine_section_seed()
    for section_id, primary, title in (
        ("world", "world-primary", "Global council approves ocean treaty"),
        ("africa_sahel", "africa-primary", "Sahel authority launches regional rail project"),
        ("filastin_middle_east", "middle-east-primary", "Middle East assembly adopts education plan"),
    ):
        seed["sources"].append(_source(primary, "official", f"{section_id}.official.example"))
        section = next(item for item in seed["sections"] if item["section_id"] == section_id)
        candidate = _candidate(f"{section_id}-recovery", primary, "missing-independent", 1)
        candidate["title"] = title
        candidate["facts"] = [candidate["title"]]
        candidate["discovery_source_ids"] = [primary]
        candidate["verification_source_ids"] = [primary]
        candidate["independent_evidence_source_ids"] = []
        candidate["evidence_eligibility"] = {"status": "INELIGIBLE", "issues": ["INDEPENDENT_EVIDENCE_MISSING"]}
        section["recovery_candidates"] = [candidate]
    class DistinctRecoveryAdapter:
        def execute(self, action: dict) -> list[dict]:
            candidate_id = action.get("recovery_candidate_id")
            if not candidate_id:
                return [{"result_type": "DEAD_END", "reason": "not-a-role-recovery"}]
            route = action.get("source_route") or {}
            if not action.get("target") or not route or route.get("role") != "INDEPENDENT":
                return [{"result_type": "DEAD_END", "reason": "not-configured-newsroom"}]
            claim = action["requested_claim"]["text"]
            url = action["target"]
            if action.get("discovery_only"):
                body = "Latest news and reports from the regional newsroom. " * 6
                return [{"url": url, "title": "Latest news", "text": body, "published_at": DATE,
                         "fetch_status": "FETCHED", "content_hash": hashlib.sha256(body.encode()).hexdigest(),
                         "links": [{"url": url.rstrip("/") + "/news/" + candidate_id + "-2099-12-29",
                                    "text": claim + " " + DATE}]}]
            body = "Our reporter independently observed that " + claim + ".\n" + (
                "The regional office provided application forms and explained access conditions. " * 3)
            return [{
                "url": url, "title": claim, "text": body, "fetch_status": "FETCHED",
                "published_at": DATE, "retrieved_at": f"{DATE}T08:00:00+00:00",
                "content_hash": hashlib.sha256(body.encode()).hexdigest(),
                "article_metadata": {"publisher": {"name": route["name"]}, "jsonld_article_types": ["NewsArticle"]},
                "article_attribution": {"author_byline": "Fixture Reporter", "article_origin_state": "ORIGINAL_UNKNOWN"},
            }]

    definitions = {item.name: item for item in build_stage_definitions(
        NoArticleProvider(),
        seed_research_packet=seed,
        research_adapter=DistinctRecoveryAdapter(),
        offline_replay=True,
    )}
    context = __import__("dragon.stages", fromlist=["StageContext"]).StageContext(ROOT, DATE, tmp_path, tmp_path, 1)
    for name in (
        "source_monitoring", "research", "source_intelligence", "research_planning",
        "deep_research", "deep_research_execution", "research_recovery",
    ):
        if name == "research_recovery" and not listing_plan:
            # With all slots reserved, listings alone must never close a gap.
            with pytest.raises(StageFailure, match="targeted source recovery"):
                definitions[name].runner(context)
        else:
            definitions[name].runner(context)
    recovery = json.loads((tmp_path / "research-recovery" / "plan.json").read_text(encoding="utf-8"))
    yield_report = json.loads((tmp_path / "deep-research" / "yield-report.json").read_text(encoding="utf-8"))
    recovered = json.loads((tmp_path / "research" / "recovered-research-packet.json").read_text(encoding="utf-8"))
    report = json.loads((tmp_path / "deep-research/execution-report.json").read_text(encoding="utf8"))
    observations = [o for job in report["jobs"] for o in job["observations"]]
    listings_seen = [o for o in observations if o["page_type"] == "LISTING_PAGE"]
    assert len(listings_seen) == 3 and all(o["verification_status"] != "VALIDATED_EVIDENCE" for o in listings_seen)
    if not listing_plan:
        assert recovery["status"] == "RECOVERY_REQUIRED"
        assert recovery["article_generation_allowed"] is False
        return
    assert sum(o["source_class"] == "independent" and o["verification_status"] == "VALIDATED_EVIDENCE"
               for o in observations) == 3
    assert recovery["status"] == "PASS"
    assert recovery["article_generation_allowed"] is True
    assert yield_report["recovery_needs_closed"] >= 3
    assert yield_report["new_distinct_events"] >= 2
    assert {item["section_id"] for item in recovered["sections"] if item["status"] == "ACTIVE"} >= {"world", "africa_sahel", "filastin_middle_east"}
