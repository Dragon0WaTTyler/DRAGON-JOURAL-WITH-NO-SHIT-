"""Network-free route planning checks without operational captures."""
from pathlib import Path

import pytest

from dragon.deep_research import create_lead, start_research_job, load_deep_research_config
from dragon.deep_research_executor import HttpResearchAdapter, plan_research_actions
from dragon.providers import SECTION_HEADINGS
from dragon.source_coverage import load_source_coverage, desk_recovery_context

ROOT = Path(__file__).resolve().parents[1]


def test_configured_routes_fail_closed_without_grant_without_dispatch():
    coverage = load_source_coverage(ROOT / "config/source-coverage.yaml", {s for s, _ in SECTION_HEADINGS})
    routes = desk_recovery_context(coverage, "service", capability="SERVICE")["configured_discovery_routes"]
    restricted = [r for r in routes if r.get("request_policy_required")]
    assert restricted
    for route in restricted:
        adapter = HttpResearchAdapter()
        adapter.source_transport = lambda *args: pytest.fail("Unapproved route reached dispatch")
        result = adapter.execute({"action_type": "FETCH_CONFIGURED_SOURCE", "target": route["url"], "timeout_seconds": 15, "source_route": route})
        assert result[0]["reason"] == "SOURCE_POLICY_REQUIRED"


def test_native_planner_consumes_empirical_route_without_granting_evidence():
    coverage = load_source_coverage(ROOT / "config/source-coverage.yaml", {s for s, _ in SECTION_HEADINGS})
    ctx = desk_recovery_context(coverage, "meknes_local")
    route = next(r for r in ctx["configured_discovery_routes"] if r["route_id"] == "commune-meknes-home")
    config = load_deep_research_config(ROOT / "config/deep-research.yaml")
    lead = create_lead(desk="service", topic="Municipal public transport", discovery_source={}, observed_at="2026-12-11", reason_interesting="Captured municipal route")
    need = {"need_id": "BREADTH:accountability_and_service:2", "kind": "NEED_ACCOUNTABILITY_AND_SERVICE", "recovery_mode": "DISCOVER_NEW_EVENT_FOR_SEMANTIC_NEED",
        "target_editorial_function": "SERVICE", "query_context": {"research_date": "2026-12-11"},
        "search_constraints": {"configured_source_routes": [route], "configured_discovery_routes": [route]},
        "event_acquisition_plan": {"target_editorial_function": "SERVICE"}}
    job = start_research_job(lead, config, budget_class="STANDARD", recovery_needs=[need])
    actions = plan_research_actions(job, config)
    assert any(a.get("source_route", {}).get("route_id") == route["route_id"] and a["action_type"] == "FETCH_CONFIGURED_SOURCE" and a["discovery_only"] for a in actions)
    hespress = next(r for r in ctx["configured_discovery_routes"] if r["source_id"] == "hespress-ar")
    assert hespress["discovery_only"] and not hespress["independent_reporting_capable"]
    assert not {r["route_id"] for r in ctx["configured_discovery_routes"]} & {"cdc-actualites", "cdc-publications"}
