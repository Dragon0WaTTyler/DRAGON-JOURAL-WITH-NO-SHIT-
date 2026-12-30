"""Concrete DRAGON V5 stages shared by production and synthetic acceptance runs."""

from __future__ import annotations

import json
from pathlib import Path
from copy import deepcopy

from jsonschema import Draft202012Validator

from dragon.builtin_stages import preflight_stage
from dragon.archive import ArchiveError, DisabledGitArchiveProvider
from dragon.assets import asset_record, build_asset_manifest, validate_asset_manifest
from dragon.artwork import artwork_provider_from_config
from dragon.change_monitoring import (
    ChangeMonitoringError,
    find_previous_monitor_report,
    load_change_watchlist,
    monitor_watchlist,
)
from dragon.config import load_local_config, load_mapping
from dragon.deep_research import (
    DeepResearchError,
    build_deep_research_state,
    load_deep_research_config,
    validate_deep_research_state,
)
from dragon.deep_research_executor import (
    RoundActionBudget,
    apply_executor_results_to_packet,
    build_research_yield_report,
    execute_scheduled_research_jobs,
    plan_research_actions,
    schedule_research_actions,
)
from dragon.continuity import build_snapshot, prior_context
from dragon.design import (
    build_artwork_request,
    build_cover_brief,
    build_hero_art_prompt,
    build_layout_plan,
    validate_cover_brief,
    validate_layout_plan,
)
from dragon.design_system import DesignSystemError, design_source_paths
from dragon.discovery import (
    DiscoveryError,
    load_provider_registry,
    provider_prompt_context,
    registry_report,
)
from dragon.editorial import adversarial_review, chief_editor_report, factcheck_report
from dragon.epubcheck import EPUBCheckError, resolve_epubcheck_jar, run_epubcheck
from dragon.evidence import build_claim_graph, validate_claim_graph
from dragon.evolution import build_evolution_report
from dragon.language import decode_utf8, validate_arabic_text
from dragon.investigations import InvestigationError, update_investigation_dossiers
from dragon.layout_doctor import apply_layout_doctor
from dragon.media_critic import build_media_critic, validate_media_critic
from dragon.providers import EditorialProvider, ProviderError, SECTION_HEADINGS
from dragon.provider_targeting import build_research_targeting
from dragon.research_planning import (
    DEFAULT_BUDGET_CONFIG,
    ResearchPlanningError,
    build_research_plan,
    load_research_budget_config,
    validate_research_plan,
)
from dragon.research_recovery import build_recovery_plan, validate_recovery_plan
from dragon.research_finality import apply_research_finality, build_research_finality, validate_research_finality
from dragon.hard_acquisition import candidate_claim_contexts
from dragon.deep_research_executor import continue_required_research_jobs, merge_required_research_continuations
from dragon.source_coverage import SourceCoverageError, load_source_coverage
from dragon.science import science_integrity_report, validate_science_report
from dragon.source_intelligence import build_source_intelligence
from dragon.publication import (
    artifact_manifest,
    build_epub,
    build_html,
    build_cover_png,
    build_pdf_contact_sheet,
    render_pdf,
    validate_epub,
    validate_pdf,
    validate_pdf_visuals,
    validate_publication_source,
)
from dragon.stages import StageContext, StageDefinition, StageFailure, StageResult
from dragon.state import atomic_write_json, runtime_fingerprint, sha256_file
from dragon.whatsapp import DisabledWhatsAppProvider, WhatsAppError


def _load(path: Path) -> dict | list:
    return json.loads(path.read_text(encoding="utf-8"))


def _mandatory_hard_lanes(packet: dict, context: StageContext) -> tuple[str, ...]:
    receipt = context.run_dir / "research" / "targeting-request.json"
    if receipt.exists():
        return tuple(sorted({target["semantic_lane"] for target in _load(receipt).get("unresolved_targets", [])
                             if target.get("hard") and target.get("mandatory") and target.get("semantic_lane") in {"ACCOUNTABILITY", "SERVICE"}}))
    return tuple(sorted({str(item.get("target_id") or "").split(":")[-1]
        for item in packet.get("provider_response_validation", {}).get("hard_targets", [])
        if item.get("target_id") in {"HARD:ACCOUNTABILITY", "HARD:SERVICE"}}))


def _write_text(path: Path, value: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8", newline="\n")
    return path


def _json_stage(name: str, prerequisites: tuple[str, ...], runner):
    return StageDefinition(name=name, prerequisites=prerequisites, runner=runner)


def _aggregate_research_epoch_execution(execution: dict, epoch1_execution: dict | None) -> dict:
    """Build the read-only telemetry view across both bounded research epochs.

    The production execution checkpoint remains Epoch 0 for resume/finality
    compatibility, while yield telemetry must account for any bounded Epoch 1
    continuation.  This helper changes reporting only; it does not rerun
    actions, alter budgets, or merge evidence semantics.
    """
    if not isinstance(epoch1_execution, dict) or epoch1_execution.get("status") != "EXECUTED":
        return execution
    epoch0_jobs = [item for item in execution.get("jobs", []) if isinstance(item, dict)]
    epoch1_jobs = [item for item in epoch1_execution.get("jobs", []) if isinstance(item, dict)]
    aggregate = dict(execution)
    aggregate["jobs"] = [*epoch0_jobs, *epoch1_jobs]
    aggregate["actions_planned"] = [
        action for job in aggregate["jobs"] for action in job.get("actions", [])
        if isinstance(action, dict)
    ]
    aggregate["recovery_epochs"] = {
        "epoch_0": {"jobs": len(epoch0_jobs), "actions": sum(len(job.get("actions", [])) for job in epoch0_jobs)},
        "epoch_1": {"jobs": len(epoch1_jobs), "actions": sum(len(job.get("actions", [])) for job in epoch1_jobs)},
    }
    return aggregate


def synthetic_preflight_stage() -> StageDefinition:
    def run(context: StageContext) -> StageResult:
        report = {
            "status": "PASS",
            "mode": "synthetic",
            "edition_date": context.edition_date,
            "warning": "اختبار محلي صريح؛ فحوص الشبكة ومزود التحرير غير مطبقة",
            "blocking_failures": [],
            "checks": [
                {"name": "synthetic_mode_explicit", "status": "PASS"},
                {"name": "production_preflight", "status": "NOT_APPLICABLE"},
            ],
        }
        path = context.run_dir / "preflight.json"
        atomic_write_json(path, report)
        return StageResult(outputs=(path,))

    return StageDefinition("preflight", (), run)


def build_stage_definitions(
    provider: EditorialProvider,
    *,
    synthetic: bool = False,
    archive_provider=None,
    whatsapp_provider=None,
    research_adapter=None,
    seed_research_packet: dict | None = None,
    offline_replay: bool = False,
    continuity_context: dict | None = None,
    host_evidence_handoff=None,
) -> list[StageDefinition]:
    """Build V5 stages.

    ``seed_research_packet`` is a structurally validated provider research
    checkpoint.  It is used only by provider-backed acceptance/replay runs so
    the provider is called once for research, then its result enters the same
    source-intelligence, deep-research, recovery, and final-sufficiency path
    as every other V5 packet.  It never relaxes article-generation gates.
    """
    archive_provider = archive_provider or DisabledGitArchiveProvider()
    whatsapp_provider = whatsapp_provider or DisabledWhatsAppProvider()
    if host_evidence_handoff is not None:
        from dragon.host_evidence_handoff import HostEvidenceHandoff
        if type(host_evidence_handoff) is not HostEvidenceHandoff or seed_research_packet is not None:
            raise ValueError("HOST_EVIDENCE_HANDOFF_INVALID_OR_SEED_CONFLICT")
        if not synthetic and not offline_replay:
            # Input preparation is qualified offline only. Neither the closed
            # native profile nor unified production accounting is established.
            raise ValueError("HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED")
    def source_monitoring(context: StageContext) -> StageResult:
        config_path = context.root / "config" / "change-watchlist.yaml"
        schema_path = context.root / "config" / "change-watchlist-schema.json"
        if synthetic and not config_path.exists():
            report = {
                "schema_version": 1,
                "status": "NOT_APPLICABLE",
                "reference_architecture": "isolated synthetic fixture has no live watchlist",
                "targets": [],
                "discovery_candidates": [],
                "summary": {
                    "configured": 0,
                    "enabled": 0,
                    "changed": 0,
                    "required_failures": [],
                    "optional_failures": [],
                },
            }
            path = context.run_dir / "source-monitoring" / "report.json"
            atomic_write_json(path, report)
            return StageResult((path,))
        try:
            watchlist = load_change_watchlist(config_path, schema_path)
        except ChangeMonitoringError as exc:
            raise StageFailure(exc.code, exc.detail) from exc
        prior_path = find_previous_monitor_report(context.root, context.edition_date)
        prior = _load(prior_path) if prior_path else None
        report = monitor_watchlist(
            watchlist, prior, execute=not synthetic and not offline_replay
        )
        path = context.run_dir / "source-monitoring" / "report.json"
        atomic_write_json(path, report)
        inputs = (config_path, schema_path, *((prior_path,) if prior_path else ()))
        if report["status"] == "FAIL":
            raise StageFailure(
                "SOURCE_MONITORING_REQUIRED_FAILED",
                ", ".join(report["summary"]["required_failures"]),
                outputs=(path,),
            )
        return StageResult((path,), inputs=inputs)

    def research(context: StageContext) -> StageResult:
        # Fresh acceptance may supply an explicit empty continuity boundary.
        # Production keeps its established historical continuity lookup unless
        # that opt-in argument is provided.
        continuity = deepcopy(continuity_context) if continuity_context is not None else prior_context(
            context.root, context.edition_date
        )
        continuity_path = context.run_dir / "research" / "continuity-context.json"
        atomic_write_json(continuity_path, continuity)
        seed_path = context.run_dir / "research" / "initial-research-packet.json"
        if seed_research_packet is not None:
            packet = deepcopy(seed_research_packet)
            if packet.get("edition_date") != context.edition_date:
                raise StageFailure(
                    "PROVIDER_PACKET_INVALID",
                    "normalized provider seed date does not match the V5 run date",
                )
            packet["provider_mode"] = provider.mode
            packet["research_input"] = {
                "kind": "PROVIDER_SEED_RESEARCH",
                "sufficiency": "PENDING_DEEP_RESEARCH_AND_RECOVERY",
            }
            atomic_write_json(seed_path, packet)
            path = context.run_dir / "research" / "research-packet.json"
            atomic_write_json(path, packet)
            return StageResult((continuity_path, seed_path, path))
        registry_path = context.root / "config" / "provider-registry.yaml"
        provider_input = dict(continuity)
        if not synthetic:
            try:
                readiness = load_local_config(context.root)["editorial_readiness"]
                provider_input["research_targeting"] = build_research_targeting(
                    context.edition_date, readiness,
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise StageFailure("PROVIDER_RESEARCH_TARGETING_INVALID", str(exc)) from exc
        monitoring_path = context.run_dir / "source-monitoring" / "report.json"
        provider_input["source_change_monitoring"] = _load(monitoring_path)
        inputs: tuple[Path, ...] = (monitoring_path,)
        if registry_path.exists():
            try:
                registry = load_provider_registry(registry_path)
            except DiscoveryError as exc:
                raise StageFailure(exc.code, exc.detail) from exc
            provider_input["source_discovery"] = provider_prompt_context(registry)
            inputs = (*inputs, registry_path, registry_path.with_name("provider-registry-schema.json"))
        coverage_path = context.root / "config" / "source-coverage.yaml"
        if coverage_path.exists():
            try:
                coverage = load_source_coverage(
                    coverage_path, {section_id for section_id, _ in SECTION_HEADINGS}
                )
            except SourceCoverageError as exc:
                raise StageFailure("SOURCE_COVERAGE_CONFIG_INVALID", str(exc)) from exc
            provider_input["research_semantics"] = coverage["research_semantics"]
            inputs = (*inputs, coverage_path)
        targeting_path = context.run_dir / "research" / "targeting-request.json"
        if not synthetic:
            atomic_write_json(targeting_path, provider_input["research_targeting"])
        handoff_outputs = ()
        if host_evidence_handoff is not None:
            from dragon.pilot_runner import PilotRunError
            try:
                handoff = host_evidence_handoff.prepare(context.edition_date)
            except (PilotRunError, OSError, ValueError, KeyError, TypeError) as exc:
                raise StageFailure("HOST_EVIDENCE_HANDOFF_INVALID", str(exc)) from exc
            provider_input["host_acquired_evidence"] = handoff
            handoff_path = context.run_dir / "research" / "host-evidence-handoff.json"
            atomic_write_json(handoff_path, handoff)
            handoff_outputs = (handoff_path,)
        try:
            packet = provider.research(context.edition_date, provider_input)
        except ProviderError as exc:
            raise StageFailure(exc.code, exc.detail, outputs=handoff_outputs) from exc
        packet["provider_mode"] = provider.mode
        path = context.run_dir / "research" / "research-packet.json"
        atomic_write_json(path, packet)
        return StageResult((continuity_path, path, *((targeting_path,) if not synthetic else ()),
                            *handoff_outputs), inputs=inputs)

    def articles(context: StageContext) -> StageResult:
        recovered_packet_path = context.run_dir / "research" / "recovered-research-packet.json"
        packet_path = recovered_packet_path if recovered_packet_path.exists() else context.run_dir / "research" / "research-packet.json"
        intelligence_path = context.run_dir / "source-intelligence" / "recovered-report.json"
        if not intelligence_path.exists():
            intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        packet = _load(packet_path)
        recovery_path = context.run_dir / "research-recovery" / "plan.json"
        recovery = _load(recovery_path)
        if isinstance(recovery.get("research_finality"), dict):
            errors = validate_research_finality(recovery["research_finality"], packet)
            if errors or not recovery.get("editorial_handoff_eligible"):
                raise StageFailure("RESEARCH_FINALITY_NOT_ACCEPTED", "; ".join(errors) or "mandatory research is not complete")
        packet["source_intelligence"] = _load(
            intelligence_path
        )
        packet["research_plan"] = _load(
            context.run_dir / "research-planning" / "plan.json"
        )
        packet["deep_research"] = _load(
            context.run_dir / "deep-research" / "state.json"
        )
        recovery = _load(context.run_dir / "research-recovery" / "plan.json")
        if recovery.get("status") != "NOT_APPLICABLE":
            packet["research_recovery"] = recovery
        try:
            values = provider.articles(packet)
        except ProviderError as exc:
            raise StageFailure(exc.code, exc.detail) from exc
        path = context.run_dir / "articles" / "articles.json"
        atomic_write_json(path, {"mode": provider.mode, "articles": values})
        return StageResult(
            (path,),
            inputs=(
                packet_path,
                intelligence_path,
                context.run_dir / "research-planning" / "plan.json",
                context.run_dir / "deep-research" / "state.json",
                context.run_dir / "research-recovery" / "plan.json",
            ),
        )

    def source_intelligence(context: StageContext) -> StageResult:
        packet_path = context.run_dir / "research" / "research-packet.json"
        report = build_source_intelligence(_load(packet_path))
        schema_path = Path(__file__).resolve().parents[1] / "config" / "source-intelligence-schema.json"
        schema = _load(schema_path)
        errors = sorted(
            Draft202012Validator(schema).iter_errors(report),
            key=lambda item: list(item.absolute_path),
        )
        if errors:
            detail = "; ".join(error.message for error in errors[:5])
            raise StageFailure("SOURCE_INTELLIGENCE_INVALID", detail)
        path = context.run_dir / "source-intelligence" / "report.json"
        atomic_write_json(path, report)
        registry_path = context.root / "config" / "provider-registry.yaml"
        registry_output = context.run_dir / "source-intelligence" / "provider-registry.json"
        registry_inputs: tuple[Path, ...] = ()
        if registry_path.exists():
            try:
                registry = load_provider_registry(registry_path)
            except DiscoveryError as exc:
                raise StageFailure(exc.code, exc.detail, outputs=(path,)) from exc
            provider_report = registry_report(registry)
            registry_inputs = (
                registry_path,
                registry_path.with_name("provider-registry-schema.json"),
            )
        else:
            provider_report = {
                "schema_version": 1,
                "status": "NOT_APPLICABLE",
                "reason": "isolated fixture root has no provider registry",
                "providers": [],
            }
        atomic_write_json(registry_output, provider_report)
        if provider_report["status"] == "FAIL":
            raise StageFailure(
                "PROVIDER_REGISTRY_UNAVAILABLE",
                "required discovery provider is unavailable",
                outputs=(path, registry_output),
            )
        return StageResult(
            (path, registry_output), inputs=(packet_path, *registry_inputs)
        )

    def deep_research(context: StageContext) -> StageResult:
        packet_path = context.run_dir / "research" / "research-packet.json"
        intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        research_plan_path = context.run_dir / "research-planning" / "plan.json"
        monitoring_path = context.run_dir / "source-monitoring" / "report.json"
        path = context.run_dir / "deep-research" / "state.json"
        if synthetic:
            report = {
                "schema_version": 1, "status": "NOT_APPLICABLE", "jobs": [],
                "reason": "synthetic publication fixture does not simulate open-ended research",
            }
            atomic_write_json(path, report)
            return StageResult((path,), inputs=(packet_path, intelligence_path, research_plan_path))
        coverage_path = context.root / "config" / "source-coverage.yaml"
        config_path = context.root / "config" / "deep-research.yaml"
        schema_path = context.root / "config" / "deep-research-schema.json"
        try:
            deep_config = load_deep_research_config(config_path, schema_path)
            coverage = load_source_coverage(
                coverage_path, {section_id for section_id, _ in SECTION_HEADINGS}
            )
            readiness = load_local_config(context.root)["editorial_readiness"]
        except (DeepResearchError, SourceCoverageError, ValueError) as exc:
            raise StageFailure("DEEP_RESEARCH_CONFIG_INVALID", str(exc)) from exc
        packet = _load(packet_path)
        intelligence = _load(intelligence_path)
        recovery = build_recovery_plan(packet, intelligence, coverage, readiness, mandatory_research_lanes=_mandatory_hard_lanes(packet, context))
        monitoring = _load(monitoring_path)
        try:
            report = build_deep_research_state(
                packet, intelligence, _load(research_plan_path), recovery, deep_config,
                discovery_signals=monitoring.get("discovery_candidates", []),
                run_scope_id=context.run_dir.name,
            )
        except DeepResearchError as exc:
            code = (
                "RECOVERY_JOB_MATERIALIZATION_FAILED"
                if str(exc).startswith("RECOVERY_JOB_MATERIALIZATION_FAILED")
                else "DEEP_RESEARCH_STATE_BUILD_FAILED"
            )
            raise StageFailure(code, str(exc)) from exc
        issues = validate_deep_research_state(report)
        atomic_write_json(path, report)
        if issues:
            raise StageFailure("DEEP_RESEARCH_STATE_INVALID", "; ".join(issues), outputs=(path,))
        return StageResult(
            (path,),
            inputs=(packet_path, intelligence_path, research_plan_path, monitoring_path, coverage_path, config_path, schema_path),
        )

    def deep_research_execution(context: StageContext) -> StageResult:
        state_path = context.run_dir / "deep-research" / "state.json"
        path = context.run_dir / "deep-research" / "execution-report.json"
        state = _load(state_path)
        schedule_outputs: tuple[Path, ...] = ()
        if synthetic:
            report = {
                "schema_version": 1, "status": "NOT_APPLICABLE", "jobs": [],
                "reason": "synthetic publication fixture does not invoke research adapters",
            }
            atomic_write_json(path, report)
            return StageResult((path,), inputs=(state_path,))
        elif research_adapter is None:
            actions = [
                action
                for job in state.get("jobs", [])
                for action in plan_research_actions(job, load_deep_research_config(
                    context.root / "config" / "deep-research.yaml",
                    context.root / "config" / "deep-research-schema.json",
                ))
            ]
            report = {
                "schema_version": 1,
                "status": "ADAPTER_UNCONFIGURED",
                "actions_planned": actions,
                "jobs": [],
                "reason": "No non-generative research adapter was supplied; recovery remains fail-closed.",
            }
        else:
            config = load_deep_research_config(
                context.root / "config" / "deep-research.yaml",
                context.root / "config" / "deep-research-schema.json",
            )
            all_jobs = list(state.get("jobs", []))
            mandatory_lanes = _mandatory_hard_lanes(_load(context.run_dir / "research/research-packet.json"), context) if (context.run_dir / "research/targeting-request.json").exists() else ()
            schedule = schedule_research_actions(all_jobs, config, mandatory_lanes=mandatory_lanes,
                acquisition_receipt={} if mandatory_lanes else None,
                remaining_total_actions=2 * config['executor']['maximum_actions_per_round'],
                candidate_claim_contexts=candidate_claim_contexts(_load(context.run_dir / 'research/research-packet.json')) if mandatory_lanes else None)
            schedule_path = context.run_dir / "deep-research" / "scheduler-allocation.json"
            atomic_write_json(schedule_path, schedule)
            schedule_outputs = (schedule_path,)
            actions_by_job: dict[str, list[dict]] = {}
            for action in schedule["actions"]:
                actions_by_job.setdefault(action["job_id"], []).append(action)
            round_budget = RoundActionBudget(config["executor"]["maximum_actions_per_round"], schedule["actions"],
                acquisition=schedule.get('hard_acquisition'), mandatory_lanes=mandatory_lanes,
                remaining_total_actions=2 * config['executor']['maximum_actions_per_round'],
                general_action=schedule.get('general_opportunity'))
            executions = execute_scheduled_research_jobs(all_jobs, research_adapter, config, actions_by_job, round_budget)
            report = {
                "schema_version": 1,
                "status": "EXECUTED",
                "jobs": executions,
                "general_opportunity": schedule.get('general_opportunity'),
                "round_execution_budget": round_budget.report(),
                "actions_planned": [action for item in executions for action in item["actions"]],
                "deferred_jobs": [
                    {
                        "job_id": job["job_id"],
                        "desk": job["lead"]["desk"],
                        "reason": "ROUND_BUDGET_PRIORITY_AND_FAIRNESS",
                    }
                    for job in all_jobs if job["job_id"] not in actions_by_job
                ],
                "deferred_actions": schedule["deferred_actions"],
                "hard_lane_reservation": deepcopy(
                    schedule.get("budget_allocation", {}).get("hard_lane_reservation", {})
                ),
            }
        executions_by_job = {
            item.get("job", {}).get("job_id"): item
            for item in report.get("jobs", []) if isinstance(item, dict)
        }
        reservation = report.get("hard_lane_reservation", {})
        reservation["hard_lane_actions_executed"] = {
            lane: sum(1 for action in report.get("actions_planned", [])
                if str(action.get("target_editorial_function") or "").upper() == lane)
            for lane in reservation.get("active_hard_lanes", [])
        }
        actions_by_need: dict[str, list[str]] = {}
        for action in report.get("actions_planned", []):
            need_id = action.get("recovery_need_id")
            if isinstance(need_id, str):
                actions_by_need.setdefault(need_id, []).append(action["action_id"])
        report["recovery_job_mappings"] = [
            {
                **mapping,
                "action_ids": actions_by_need.get(mapping["recovery_need_id"], []),
                "execution_state": (
                    "EXECUTED" if mapping["job_id"] in executions_by_job
                    else "DEFERRED" if actions_by_need.get(mapping["recovery_need_id"])
                    else "NOT_SCHEDULED"
                ),
            }
            for mapping in state.get("recovery_job_mappings", [])
        ]
        report["yield"] = build_research_yield_report(report)
        atomic_write_json(path, report)
        return StageResult(
            (path, *schedule_outputs), inputs=(
                state_path, context.root / "config" / "deep-research.yaml",
                context.root / "config" / "deep-research-schema.json",
                *((context.run_dir / "research/targeting-request.json", context.run_dir / "research/research-packet.json")
                  if (context.run_dir / "research/targeting-request.json").exists() else ()),
            ),
        )

    def research_recovery(context: StageContext) -> StageResult:
        packet_path = context.run_dir / "research" / "research-packet.json"
        intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        execution_path = context.run_dir / "deep-research" / "execution-report.json"
        path = context.run_dir / "research-recovery" / "plan.json"
        if synthetic:
            report = {
                "schema_version": 1,
                "status": "NOT_APPLICABLE",
                "reason": "synthetic fixture bypasses production research recovery",
                "needs": [],
                "article_generation_allowed": True,
            }
            atomic_write_json(path, report)
            return StageResult((path,), inputs=(packet_path, intelligence_path))
        coverage_path = context.root / "config" / "source-coverage.yaml"
        try:
            coverage = load_source_coverage(
                coverage_path, {section_id for section_id, _ in SECTION_HEADINGS}
            )
            readiness = load_local_config(context.root)["editorial_readiness"]
        except (SourceCoverageError, ValueError) as exc:
            raise StageFailure("SOURCE_COVERAGE_CONFIG_INVALID", str(exc)) from exc
        packet = _load(packet_path)
        intelligence = _load(intelligence_path)
        initial_packet = packet
        initial_intelligence = intelligence
        initial_recovery = build_recovery_plan(
            initial_packet, initial_intelligence, coverage, readiness, mandatory_research_lanes=_mandatory_hard_lanes(initial_packet, context)
        )
        execution = _load(execution_path)
        epoch0_hard_telemetry = deepcopy(execution.get("hard_lane_reservation") or {})
        outputs: tuple[Path, ...] = (path,)
        if execution.get("status") == "EXECUTED":
            combined = {
                "source_packet_patch": {
                    "sources": [
                        source for item in execution.get("jobs", [])
                        for source in item.get("source_packet_patch", {}).get("sources", [])
                    ],
                    "candidate_evidence_updates": [
                        update for item in execution.get("jobs", [])
                        for update in item.get("source_packet_patch", {}).get("candidate_evidence_updates", [])
                    ],
                    "candidate_discoveries": [
                        discovery for item in execution.get("jobs", [])
                        for discovery in item.get("source_packet_patch", {}).get("candidate_discoveries", [])
                    ],
                    "event_leads": [
                        lead for item in execution.get("jobs", [])
                        for lead in item.get("source_packet_patch", {}).get("event_leads", [])
                    ],
                    "event_bundles": [
                        bundle for item in execution.get("jobs", [])
                        for bundle in item.get("source_packet_patch", {}).get("event_bundles", [])
                    ],
                    "semantic_pivot_attempts": [
                        attempt for item in execution.get("jobs", [])
                        for attempt in item.get("source_packet_patch", {}).get("semantic_pivot_attempts", [])
                    ],
                    "semantic_pivot_source_classes": [
                        source_class for item in execution.get("jobs", [])
                        for source_class in item.get("source_packet_patch", {}).get("semantic_pivot_source_classes", [])
                    ],
                },
                "recovery_attempts": [
                    need_id for item in execution.get("jobs", [])
                    for need_id in item.get("recovery_attempts", [])
                ],
            }
            packet = apply_executor_results_to_packet(packet, combined)
            intelligence = build_source_intelligence(packet)
            recovered_packet_path = context.run_dir / "research" / "recovered-research-packet.json"
            recovered_intelligence_path = context.run_dir / "source-intelligence" / "recovered-report.json"
            atomic_write_json(recovered_packet_path, packet)
            atomic_write_json(recovered_intelligence_path, intelligence)
            outputs = (path, recovered_packet_path, recovered_intelligence_path)
        # Execution reports are grouped by deep-research job.  Use the
        # flattened list assembled above, not a nonexistent top-level field,
        # so completed bounded attempts are visible to final recovery.
        attempts = {
            need_id: 1 for need_id in combined["recovery_attempts"]
        } if execution.get("status") == "EXECUTED" else None
        report = build_recovery_plan(packet, intelligence, coverage, readiness, attempts_by_need=attempts, mandatory_research_lanes=_mandatory_hard_lanes(packet, context))
        epoch0_hard_telemetry["hard_lane_actions_executed"] = {
            lane: sum(
                1 for action in execution.get("actions_planned", [])
                if str(action.get("target_editorial_function") or "").upper() == lane
            )
            for lane in epoch0_hard_telemetry.get("active_hard_lanes", [])
        }
        epoch0_hard_telemetry["hard_lane_closure_state"] = {
            lane: (
                "CLOSED" if not any(
                    str(need.get("target_editorial_function") or "").upper() == lane
                    for need in report.get("needs", [])
                ) else "OPEN"
            )
            for lane in epoch0_hard_telemetry.get("active_hard_lanes", [])
        }
        # Recovery is state-dependent: Epoch 0 observations can create new
        # candidate-specific P0 needs.  Execute exactly one delta epoch before
        # deciding readiness; never restart the full deep-research tree.
        epoch0_signatures = {
            item["need_id"]: json.dumps(item, sort_keys=True, ensure_ascii=False)
            for item in initial_recovery.get("needs", [])
        }
        initial_state = _load(context.run_dir / "deep-research" / "state.json")
        deferred_need_ids = {
            need["need_id"] for job in initial_state.get("jobs", [])
            if job.get("action_deferral_reason") == "PROVIDER_NO_RESULT_REQUIRES_RECOVERY_EPOCH"
            for need in job.get("recovery_needs", [])
        }
        delta_needs = [
            item for item in report.get("needs", [])
            if item["need_id"] in deferred_need_ids
            or epoch0_signatures.get(item["need_id"]) != json.dumps(item, sort_keys=True, ensure_ascii=False)
        ]
        mandatory_lanes = _mandatory_hard_lanes(packet, context) if (context.run_dir / "research/targeting-request.json").exists() else ()
        config = load_deep_research_config(context.root / "config/deep-research.yaml", context.root / "config/deep-research-schema.json")
        continuation_jobs = continue_required_research_jobs(initial_state, execution, config, mandatory_lanes)
        open_lanes = {n.get("target_editorial_function") for n in report.get("needs", [])}
        continuation_jobs = [j for j in continuation_jobs if j.get('general_opportunity_continuation')
                            or any(a.get("target_editorial_function") in open_lanes
                                   for a in j["required_continuation_actions"])]
        continuation_needs = {n["need_id"] for j in continuation_jobs for n in j.get("recovery_needs", [])}
        continuation_lanes = {a.get("target_editorial_function") for j in continuation_jobs for a in j["required_continuation_actions"]}
        delta_needs = [n for n in report.get("needs", []) if n in delta_needs or n["need_id"] in continuation_needs or n.get("target_editorial_function") in continuation_lanes]
        epoch1_execution = {"schema_version": 1, "status": "NOT_REQUIRED", "jobs": [], "actions_planned": []}
        epoch1_state = None
        # A carried GENERAL opportunity is eligible for its bounded best-effort
        # dispatch after mandatory acquisition settles, even when it closed all
        # recovery needs and therefore has no delta need to materialize.
        if delta_needs or any(job.get("general_opportunity_continuation") for job in continuation_jobs):
            config = load_deep_research_config(
                context.root / "config" / "deep-research.yaml",
                context.root / "config" / "deep-research-schema.json",
            )
            epoch1_state = build_deep_research_state(
                packet, intelligence, _load(context.run_dir / "research-planning" / "plan.json"),
                {"needs": delta_needs, "status": report["status"]}, config,
                run_scope_id=context.run_dir.name, recovery_epoch=1, recovery_only=True,
            )
            if continuation_jobs:
                # A renumbered or materially changed need is new work. Keep its
                # native job and the old exact obligations as separate lineage;
                # neither may silently replace the other's required searches.
                epoch1_state = merge_required_research_continuations(epoch1_state, continuation_jobs, delta_needs)
            materialization_issues = validate_deep_research_state(epoch1_state)
            if materialization_issues:
                raise StageFailure("RECOVERY_JOB_MATERIALIZATION_FAILED", "; ".join(materialization_issues))
            epoch1_state_path = context.run_dir / "deep-research" / "epoch-1-state.json"
            epoch1_inputs_path = context.run_dir / "deep-research" / "epoch-1-inputs.json"
            # The recovered packet is updated again after execution. Preserve
            # the exact intermediate inputs used for this delta materialization.
            atomic_write_json(epoch1_inputs_path, {
                "packet": packet, "intelligence": intelligence,
                "recovery_plan": {"needs": delta_needs, "status": report["status"]},
            })
            atomic_write_json(epoch1_state_path, epoch1_state)
            outputs = (*outputs, epoch1_state_path, epoch1_inputs_path)
            if research_adapter is not None:
                general_executed = any(not a.get("target_editorial_function") for j in execution.get("jobs", []) for a in j.get("actions", []))
                schedule = schedule_research_actions(epoch1_state["jobs"], config, mandatory_lanes=mandatory_lanes,
                    general_opportunity_executed=general_executed,
                    acquisition_receipt=(execution.get('round_execution_budget') or {}).get('hard_acquisition'),
                    remaining_total_actions=config['executor']['maximum_actions_per_round'])
                epoch1_schedule_path = context.run_dir / "deep-research" / "epoch-1-scheduler-allocation.json"
                atomic_write_json(epoch1_schedule_path, schedule)
                outputs = (*outputs, epoch1_schedule_path)
                by_job: dict[str, list[dict]] = {}
                for action in schedule["actions"]:
                    by_job.setdefault(action["job_id"], []).append(action)
                round_budget = RoundActionBudget(config["executor"]["maximum_actions_per_round"], schedule["actions"],
                    acquisition=schedule.get('hard_acquisition'), mandatory_lanes=mandatory_lanes,
                    remaining_total_actions=config['executor']['maximum_actions_per_round'],
                    general_action=schedule.get('general_opportunity'))
                epoch1_execution = {
                    "schema_version": 1, "status": "EXECUTED", "recovery_epoch": 1,
                    "general_opportunity": schedule.get('general_opportunity'),
                    "jobs": execute_scheduled_research_jobs(epoch1_state['jobs'], research_adapter, config, by_job, round_budget),
                    "deferred_actions": schedule["deferred_actions"],
                    "hard_lane_reservation": deepcopy(
                        schedule.get("budget_allocation", {}).get("hard_lane_reservation", {})
                    ),
                }
                epoch1_execution["round_execution_budget"] = round_budget.report()
                epoch1_execution["actions_planned"] = [
                    action for item in epoch1_execution["jobs"] for action in item["actions"]
                ]
                second_combined = {
                    "source_packet_patch": {
                        key: [value for item in epoch1_execution["jobs"] for value in item.get("source_packet_patch", {}).get(key, [])]
                        for key in ("sources", "candidate_evidence_updates", "candidate_discoveries", "event_leads", "event_bundles", "semantic_pivot_attempts", "semantic_pivot_source_classes")
                    }
                }
                packet = apply_executor_results_to_packet(packet, second_combined)
                intelligence = build_source_intelligence(packet)
                # Epoch-1 is a bounded continuation of the same recovery
                # state.  Persist its packet patch before planning the final
                # recovery result so pivot attempts, source-class memory, and
                # Event-A/Event-B bundles survive resume and audit.
                atomic_write_json(recovered_packet_path, packet)
                atomic_write_json(recovered_intelligence_path, intelligence)
                report = build_recovery_plan(packet, intelligence, coverage, readiness, mandatory_research_lanes=_mandatory_hard_lanes(packet, context))
                epoch1_execution["hard_lane_reservation"]["hard_lane_closure_state"] = {
                    lane: (
                        "CLOSED" if not any(
                            str(need.get("target_editorial_function") or "").upper() == lane
                            for need in report.get("needs", [])
                        ) else "OPEN"
                    )
                    for lane in epoch1_execution["hard_lane_reservation"].get("active_hard_lanes", [])
                }
            reservation = epoch1_execution.get("hard_lane_reservation", {})
            reservation["hard_lane_actions_executed"] = {
                lane: sum(1 for action in epoch1_execution.get("actions_planned", [])
                          if str(action.get("target_editorial_function") or "").upper() == lane)
                for lane in reservation.get("active_hard_lanes", [])
            }
            epoch1_execution_path = context.run_dir / "deep-research" / "epoch-1-execution-report.json"
            atomic_write_json(epoch1_execution_path, epoch1_execution)
            outputs = (*outputs, epoch1_execution_path)
        if _mandatory_hard_lanes(initial_packet, context):
            targeting_path = context.run_dir / "research" / "targeting-request.json"
            targeting = _load(targeting_path) if targeting_path.exists() else {}
            config = load_deep_research_config(context.root / "config" / "deep-research.yaml",
                                               context.root / "config" / "deep-research-schema.json")
            epochs = [{"epoch": 0, "state": initial_state, "execution": execution}]
            if epoch1_state is not None:
                epochs.append({"epoch": 1, "state": epoch1_state, "execution": epoch1_execution})
            timestamps = [o.get("observed_at") for epoch in epochs for j in epoch["execution"].get("jobs", [])
                          for o in j.get("observations", []) if o.get("observed_at")]
            finality = build_research_finality(packet, targeting=targeting, epochs=epochs,
                config=config, closed_at=max(timestamps, default=context.edition_date + "T00:00:00+00:00"),
                other_research_need_ids=[n["need_id"] for n in report["needs"] if n.get("kind") != "NEED_ACCOUNTABILITY_AND_SERVICE"])
            report = apply_research_finality(report, finality)
            finality_path = context.run_dir / "research-recovery" / "finality.json"
            atomic_write_json(finality_path, finality)
            outputs = (*outputs, finality_path)
        report["recovery_epochs"] = {
            "epoch_0": {"need_count": len(initial_recovery.get("needs", [])), "execution": execution.get("status")},
            "epoch_1": {"delta_need_count": len(delta_needs), "execution": epoch1_execution.get("status"), "jobs": len((epoch1_state or {}).get("recovery_job_mappings", []))},
        }
        report["hard_lane_epochs"] = {
            "epoch_0": epoch0_hard_telemetry,
            "epoch_1": deepcopy(epoch1_execution.get("hard_lane_reservation") or {}),
        }
        final_unmapped = set(item["need_id"] for item in report.get("needs", [])) - {
            item["recovery_need_id"] for item in (epoch1_state or {}).get("recovery_job_mappings", [])
        } - set(epoch0_signatures)
        if final_unmapped:
            raise StageFailure("RECOVERY_JOB_MATERIALIZATION_FAILED", ", ".join(sorted(final_unmapped)))
        yield_path = context.run_dir / "deep-research" / "yield-report.json"
        telemetry_execution = _aggregate_research_epoch_execution(execution, epoch1_execution)
        yield_report = build_research_yield_report(
            telemetry_execution,
            recovery_before=initial_recovery,
            recovery_after=report,
            intelligence_before=initial_intelligence,
            intelligence_after=intelligence,
        )
        yield_report["recovery_epochs"] = deepcopy(report["recovery_epochs"])
        atomic_write_json(yield_path, yield_report)
        outputs = (*outputs, yield_path)
        issues = validate_recovery_plan(report)
        atomic_write_json(path, report)
        if issues:
            raise StageFailure("RESEARCH_RECOVERY_PLAN_INVALID", "; ".join(issues), outputs=(path,))
        if report["status"] != "PASS":
            code = "RESEARCH_INSUFFICIENT" if report["status"] == "RESEARCH_INSUFFICIENT" else "RESEARCH_RECOVERY_REQUIRED"
            raise StageFailure(
                code,
                "targeted source recovery is required before article generation",
                outputs=outputs,
            )
        return StageResult(outputs, inputs=(packet_path, intelligence_path, context.run_dir / "deep-research" / "state.json", execution_path, coverage_path, *((targeting_path,) if _mandatory_hard_lanes(initial_packet, context) and targeting_path.exists() else ())))

    def research_planning(context: StageContext) -> StageResult:
        packet_path = context.run_dir / "research" / "research-packet.json"
        intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        budget_path = context.root / "config" / "research-budget.yaml"
        budget_schema_path = context.root / "config" / "research-budget-schema.json"
        local_config_path = context.root / "config" / "local-automation.yaml"
        budget_inputs: tuple[Path, ...] = ()
        readiness_inputs: tuple[Path, ...] = ()
        if synthetic and not budget_path.exists():
            budget_config = DEFAULT_BUDGET_CONFIG
        else:
            try:
                budget_config = load_research_budget_config(budget_path, budget_schema_path)
            except ResearchPlanningError as exc:
                raise StageFailure("RESEARCH_BUDGET_CONFIG_INVALID", str(exc)) from exc
            budget_inputs = (budget_path, budget_schema_path)
        # Synthetic fixtures deliberately use isolated roots with no local
        # production configuration.  They retain their established bypass;
        # every non-synthetic run records the V5 readiness config as an input.
        if synthetic and not local_config_path.exists():
            readiness = None
        else:
            try:
                readiness = load_local_config(context.root)["editorial_readiness"]
            except ValueError as exc:
                raise StageFailure("EDITORIAL_READINESS_CONFIG_INVALID", str(exc)) from exc
            readiness_inputs = (local_config_path,)
        plan = build_research_plan(
            _load(packet_path), _load(intelligence_path), budget_config, readiness
        )
        issues = validate_research_plan(
            plan, {section_id for section_id, _ in SECTION_HEADINGS}
        )
        if issues:
            raise StageFailure("RESEARCH_PLAN_INVALID", "; ".join(issues))
        path = context.run_dir / "research-planning" / "plan.json"
        atomic_write_json(path, plan)
        return StageResult((path,), inputs=(packet_path, intelligence_path, *readiness_inputs, *budget_inputs))

    def chief_editor(context: StageContext) -> StageResult:
        values = _load(context.run_dir / "articles" / "articles.json")
        articles_value = values["articles"]
        decisions = {item["section_id"]: item for item in articles_value}
        inventory = [
            {
                "section_id": section_id,
                "heading": heading,
                "status": decisions[section_id]["status"],
                "skip_reason": decisions[section_id].get("skip_reason"),
            }
            for section_id, heading in SECTION_HEADINGS
        ]
        plan = {
            "schema_version": 5,
            "mode": provider.mode,
            "edition_date": context.edition_date,
            "language": "ar",
            "direction": "rtl",
            "section_inventory": inventory,
            "article_ids": [item["id"] for item in articles_value if item["status"] == "ACTIVE"],
            "story_types": {
                item["id"]: item.get("story_type")
                for item in articles_value if item["status"] == "ACTIVE"
            },
        }
        editorial = chief_editor_report(articles_value)
        plan["ranked_article_ids"] = editorial["ranked_article_ids"]
        plan["front_page_article_ids"] = editorial["front_page_article_ids"]
        editorial_path = context.run_dir / "editorial" / "chief-editor-report.json"
        atomic_write_json(editorial_path, editorial)
        plan_path = context.edition_dir / "edition-plan.json"
        atomic_write_json(plan_path, plan)
        packet = _load(context.run_dir / "research" / "research-packet.json")
        sources_path = context.edition_dir / "sources.json"
        atomic_write_json(sources_path, {"sources": packet["sources"]})
        lines = [f"# DRAGON — {context.edition_date}", ""]
        if synthetic:
            lines.extend(["> نسخة اختبار اصطناعية غير مخصصة للنشر.", ""])
        sources_by_id = {source["id"]: source["url"] for source in packet["sources"]}
        for item in articles_value:
            if item["status"] == "SKIPPED":
                lines.extend([f"## {item['section']}", "", f"لم ينشر هذا القسم: {item['skip_reason']}", ""])
                continue
            item["source_urls"] = [sources_by_id[source_id] for source_id in item["source_ids"]]
            lines.extend([f"## {item['section']}: {item['headline']}", "", item["standfirst"], "", f"**{item['byline']}**", ""])
            lines.extend([paragraph + "\n" for paragraph in item["body"]])
            lines.extend([f"المصدر: {sources_by_id[source_id]}" for source_id in item["source_ids"]])
            lines.append("")
        markdown = _write_text(context.edition_dir / "edition.md", "\n".join(lines))
        canonical_articles = context.edition_dir / "articles.json"
        atomic_write_json(canonical_articles, values)
        if editorial["status"] != "PASS":
            raise StageFailure(
                "CHIEF_EDITOR_FAILED",
                "; ".join(editorial["issues"]),
                outputs=(editorial_path, plan_path, sources_path, markdown, canonical_articles),
            )
        return StageResult(
            (editorial_path, plan_path, sources_path, markdown, canonical_articles),
            inputs=(
                context.run_dir / "articles" / "articles.json",
                context.run_dir / "research" / "research-packet.json",
                context.run_dir / "evidence" / "claim-graph.json",
                context.run_dir / "editorial" / "adversarial-review.json",
                context.run_dir / "factcheck" / "report.json",
            ),
        )

    def claim_evidence_graph(context: StageContext) -> StageResult:
        articles_path = context.run_dir / "articles" / "articles.json"
        intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        articles_value = _load(articles_path)["articles"]
        graph = build_claim_graph(articles_value, _load(intelligence_path))
        issues = validate_claim_graph(graph, articles_value)
        if issues:
            raise StageFailure("CLAIM_GRAPH_INVALID", "; ".join(issues))
        path = context.run_dir / "evidence" / "claim-graph.json"
        atomic_write_json(path, graph)
        return StageResult((path,), inputs=(articles_path, intelligence_path))

    def adversarial(context: StageContext) -> StageResult:
        articles_path = context.run_dir / "articles" / "articles.json"
        graph_path = context.run_dir / "evidence" / "claim-graph.json"
        plan_path = context.run_dir / "research-planning" / "plan.json"
        media_path = context.run_dir / "media-critic" / "report.json"
        report = adversarial_review(
            _load(articles_path)["articles"], _load(graph_path), _load(plan_path),
            _load(media_path),
        )
        path = context.run_dir / "editorial" / "adversarial-review.json"
        atomic_write_json(path, report)
        if report["status"] != "PASS":
            raise StageFailure(
                "ADVERSARIAL_REVIEW_FAILED", "; ".join(report["issues"]), outputs=(path,)
            )
        return StageResult((path,), inputs=(articles_path, graph_path, plan_path, media_path))

    def media_critic(context: StageContext) -> StageResult:
        articles_path = context.run_dir / "articles" / "articles.json"
        plan_path = context.run_dir / "research-planning" / "plan.json"
        intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        articles_value = _load(articles_path)["articles"]
        report = build_media_critic(
            articles_value, _load(plan_path), _load(intelligence_path)
        )
        issues = validate_media_critic(report, articles_value)
        if issues:
            raise StageFailure("MEDIA_CRITIC_INVALID", "; ".join(issues))
        path = context.run_dir / "media-critic" / "report.json"
        atomic_write_json(path, report)
        return StageResult((path,), inputs=(articles_path, plan_path, intelligence_path))

    def science_integrity(context: StageContext) -> StageResult:
        articles_path = context.run_dir / "articles" / "articles.json"
        intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        report = science_integrity_report(
            _load(articles_path)["articles"], _load(intelligence_path)
        )
        structural_issues = validate_science_report(
            report, _load(articles_path)["articles"]
        )
        if structural_issues:
            raise StageFailure("SCIENCE_REPORT_INVALID", "; ".join(structural_issues))
        path = context.run_dir / "science" / "integrity-report.json"
        atomic_write_json(path, report)
        if report["status"] != "PASS":
            raise StageFailure(
                "SCIENCE_INTEGRITY_FAILED", "; ".join(report["issues"]), outputs=(path,)
            )
        return StageResult((path,), inputs=(articles_path, intelligence_path))

    def investigation_engine(context: StageContext) -> StageResult:
        articles_path = context.run_dir / "articles" / "articles.json"
        graph_path = context.run_dir / "evidence" / "claim-graph.json"
        intelligence_path = context.run_dir / "source-intelligence" / "report.json"
        try:
            report, dossier_paths = update_investigation_dossiers(
                context.root,
                context.edition_date,
                _load(articles_path)["articles"],
                _load(graph_path),
                _load(intelligence_path),
                synthetic=synthetic,
            )
        except InvestigationError as exc:
            raise StageFailure("INVESTIGATION_DOSSIER_INVALID", str(exc)) from exc
        path = context.run_dir / "investigations" / "readiness-report.json"
        atomic_write_json(path, report)
        outputs = (path, *dossier_paths)
        if report["status"] != "PASS":
            raise StageFailure(
                "INVESTIGATION_GATE_FAILED",
                "not publication ready: " + ",".join(report["not_ready_article_ids"]),
                outputs=outputs,
            )
        return StageResult(outputs, inputs=(articles_path, graph_path, intelligence_path))

    def factcheck(context: StageContext) -> StageResult:
        articles_path = context.run_dir / "articles" / "articles.json"
        research_path = context.run_dir / "research" / "research-packet.json"
        articles_value = _load(articles_path)["articles"]
        sources = _load(research_path)["sources"]
        report = factcheck_report(articles_value, sources, synthetic=synthetic)
        report["mode"] = provider.mode
        report["warning"] = "الاختبار الاصطناعي لا يثبت صحة أخبار حقيقية" if synthetic else None
        path = context.run_dir / "factcheck" / "report.json"
        atomic_write_json(path, report)
        if report["status"] != "PASS":
            raise StageFailure("ARTICLE_FACTCHECK_FAILED", "; ".join(report["issues"]), outputs=(path,))
        return StageResult(
            (path,),
            inputs=(
                articles_path,
                research_path,
                context.run_dir / "evidence" / "claim-graph.json",
                context.run_dir / "editorial" / "adversarial-review.json",
            ),
        )

    def arabic_qa(context: StageContext) -> StageResult:
        articles_value = _load(context.edition_dir / "articles.json")["articles"]
        text = "\n".join(
            " ".join([item["section"], item["headline"], item["standfirst"], *item["body"]])
            for item in articles_value if item["status"] == "ACTIVE"
        )
        qa = validate_arabic_text(text, minimum_arabic_letters=500, allowed_latin_terms=("DRAGON",))
        path = context.run_dir / "qa" / "arabic-language.json"
        atomic_write_json(path, qa.to_dict())
        if qa.status != "PASS":
            raise StageFailure("ARABIC_LANGUAGE_QA_FAILED", "; ".join(qa.issues), outputs=(path,))
        return StageResult(
            (path,), inputs=(context.edition_dir / "articles.json",)
        )

    def cover(context: StageContext) -> StageResult:
        decisions = _load(context.edition_dir / "articles.json")["articles"]
        direction_path = context.run_dir / "cover" / "direction.json"
        direction = _load(direction_path)
        lead_id = direction["source_article_id"]
        lead = next((item for item in decisions if item.get("id") == lead_id), None)
        if lead is None:
            raise StageFailure("COVER_FAILED", "no active final-edition story is available")
        config_path = context.root / "config" / "local-automation.yaml"
        artwork_config = load_mapping(config_path) if config_path.is_file() else {}
        try:
            artwork = artwork_provider_from_config(artwork_config).prepare(
                direction, context.edition_dir / "assets" / "hero-art.png", direction_path.parent,
            )
        except ProviderError as exc:
            raise StageFailure(exc.code, exc.detail) from exc
        hero_path = artwork.path
        generated = artwork.receipt is not None
        path = build_cover_png(
            context.edition_dir / "assets" / "cover.png",
            context.edition_date,
            lead["headline"],
            lead["standfirst"],
            mode=provider.mode,
            hero_art_path=hero_path,
            composition_variant=direction["composition_variant"],
            secondary_teasers=direction.get("supporting", {}).get("top_teasers", []),
            cover_brief=direction,
        )
        try:
            from PIL import Image

            with Image.open(path) as image:
                image.verify()
                dimensions = image.size
        except Exception as exc:
            raise StageFailure("COVER_FAILED", str(exc), outputs=(path,)) from exc
        if dimensions != (827, 1169):
            raise StageFailure("COVER_FAILED", f"unexpected dimensions {dimensions}", outputs=(path,))
        brief = context.edition_dir / "cover-brief.json"
        direction["hero_art"] = {
            **direction["hero_art"],
            "classification": "AI_EDITORIAL_ART" if generated else "DETERMINISTIC_GRAPHIC",
            "generation_status": "PREPARED_ASSET_USED" if generated else "FALLBACK_USED",
            "provider_mode": artwork.provider_mode,
            "prompt": build_hero_art_prompt(direction),
        }
        if generated:
            direction["hero_art"]["receipt"] = artwork.receipt
        direction["qa"] = {
            **direction["qa"],
            "machine": {"status": "PASS", "checks": ["brief_fields", "single_archetype", "single_hero_mode", "rtl", "headline_semantics", "metadata_rail", "qr_quiet_zone", "factual_satire_provenance"]},
        }
        direction.update({
            "provider_mode": provider.mode,
            "cover_status": "COVER_GENERATED" if generated else "COVER_FALLBACK",
            "asset_type": "AI_ART_PNG_COMPOSITE" if generated else "DETERMINISTIC_PNG_FALLBACK",
            "canonical": "assets/cover.png", "hero_asset": "assets/hero-art.png",
            "accepted": True, "warning": "غلاف اختبار اصطناعي" if synthetic else None,
            "cover_provenance": {
                "cover_skill_id": direction["skill"]["skill_id"],
                "cover_skill_version": direction["skill"]["version"],
                "brief_hash": direction["brief_hash"],
                "archetype": direction["visual"]["archetype"],
                "hero_mode": direction["visual"]["hero_mode"],
                "lead_story_id": direction["source_article_id"],
                "evidence_references": direction["lead_story"]["evidence_ids"],
                "hero_art_provider_mode": artwork.provider_mode,
                "artwork_sha256": sha256_file(hero_path),
                "final_cover_sha256": sha256_file(path),
                "qa_result": "PASS",
            },
        })
        cover_issues = validate_cover_brief(direction, {item["id"] for item in decisions if item.get("status") == "ACTIVE"}, expected_date=context.edition_date, final=True)
        if cover_issues:
            raise StageFailure("COVER_PROVENANCE_INVALID", "; ".join(cover_issues), outputs=(hero_path, path))
        atomic_write_json(brief, direction)
        asset_manifest_path = context.edition_dir / "assets-manifest.json"
        asset_manifest = build_asset_manifest(
            context.edition_date,
            provider.mode,
            [
                asset_record(
                    path,
                    context.edition_dir,
                    asset_id="canonical-cover",
                    classification="AI_EDITORIAL_ART" if generated else "EDITORIAL_ILLUSTRATION",
                    role="CANONICAL_COVER",
                    source_ids=list(lead.get("source_ids", [])),
                    documentary_evidence=False,
                    generated_by="dragon-local-cover-compositor",
                    license_use_notes="DRAGON-generated edition composite; not documentary evidence.",
                    ai_generated=generated,
                ),
                asset_record(
                    hero_path,
                    context.edition_dir,
                    asset_id="hero-art",
                    classification="AI_EDITORIAL_ART" if generated else "DECORATIVE",
                    role="HERO_ART",
                    source_ids=list(lead.get("source_ids", [])),
                    documentary_evidence=False,
                    generated_by=artwork.generated_by,
                    license_use_notes=artwork.license_use_notes,
                    ai_generated=generated,
                ),
            ],
        )
        asset_manifest["cover_provenance"] = direction["cover_provenance"]
        asset_issues = validate_asset_manifest(asset_manifest, context.edition_dir)
        if asset_issues:
            raise StageFailure(
                "ASSET_PROVENANCE_INVALID", "; ".join(asset_issues), outputs=(hero_path, path, brief)
            )
        atomic_write_json(asset_manifest_path, asset_manifest)
        return StageResult(
            (hero_path, path, brief, asset_manifest_path),
            inputs=(direction_path, context.edition_dir / "articles.json",
                    *((config_path,) if config_path.is_file() else ()), *artwork.inputs),
        )

    def cover_direction(context: StageContext) -> StageResult:
        decisions = _load(context.edition_dir / "articles.json")["articles"]
        plan = _load(context.edition_dir / "edition-plan.json")
        lead_id = next(iter(plan.get("front_page_article_ids", [])), None)
        lead = next((item for item in decisions if item.get("id") == lead_id), None)
        if lead is None:
            raise StageFailure("COVER_BRIEF_INVALID", "no final lead is available")
        secondary = [
            item for item in decisions
            if item.get("status") == "ACTIVE" and item.get("id") != lead_id
        ]
        claim_graph_path = context.run_dir / "evidence" / "claim-graph.json"
        cover_skill_root = context.root if (context.root / "config" / "cover-system.json").is_file() else Path(__file__).resolve().parents[1]
        brief = build_cover_brief(
            context.edition_date, lead, secondary, synthetic=synthetic,
            claim_graph=_load(claim_graph_path), root=cover_skill_root,
        )
        issues = validate_cover_brief(
            brief,
            {item["id"] for item in decisions if item.get("status") == "ACTIVE"},
            expected_date=context.edition_date,
        )
        if issues:
            raise StageFailure("COVER_BRIEF_INVALID", "; ".join(issues))
        path = context.run_dir / "cover" / "direction.json"
        atomic_write_json(path, brief)
        request_path = path.parent / "artwork-request.json"
        atomic_write_json(request_path, build_artwork_request(brief, cover_skill_root))
        skill_inputs = (
            (cover_skill_root / "config" / "cover-system.json", cover_skill_root / "design" / "skills" / "alousbou.cover.v2.md")
            if cover_skill_root == context.root else ()
        )
        return StageResult(
            (path, request_path), inputs=(context.edition_dir / "edition-plan.json", context.edition_dir / "articles.json", claim_graph_path, *skill_inputs)
        )

    def layout_direction(context: StageContext) -> StageResult:
        articles_path = context.edition_dir / "articles.json"
        brief_path = context.edition_dir / "cover-brief.json"
        articles_value = _load(articles_path)["articles"]
        plan = build_layout_plan(articles_value, _load(brief_path))
        issues = validate_layout_plan(plan, articles_value)
        if issues:
            raise StageFailure("LAYOUT_PLAN_INVALID", "; ".join(issues))
        path = context.edition_dir / "layout-plan.json"
        atomic_write_json(path, plan)
        return StageResult((path,), inputs=(articles_path, brief_path))

    def publication_source(context: StageContext) -> StageResult:
        articles_value = [item for item in _load(context.edition_dir / "articles.json")["articles"] if item["status"] == "ACTIVE"]
        layout_plan = _load(context.edition_dir / "layout-plan.json")
        design_root = context.root / "design"
        design_inputs: tuple[Path, ...] = design_source_paths(design_root)
        if synthetic and not design_root.is_dir():
            design_root = Path(__file__).resolve().parents[1] / "design"
            design_inputs = ()
        try:
            path = build_html(
                context.edition_dir, context.edition_date, articles_value,
                mode=provider.mode, layout_plan=layout_plan, design_root=design_root,
            )
        except DesignSystemError as exc:
            raise StageFailure("DESIGN_SYSTEM_INVALID", str(exc)) from exc
        document = decode_utf8(path.read_bytes())
        issues = validate_publication_source(document, articles_value, layout_plan)
        if issues:
            raise StageFailure("PUBLICATION_SOURCE_INVALID", "; ".join(issues), outputs=(path,))
        return StageResult(
            (path, context.edition_dir / "print-v5.css"),
            inputs=(
                context.edition_dir / "articles.json",
                context.edition_dir / "edition-plan.json",
                context.edition_dir / "assets" / "cover.png",
                context.edition_dir / "assets-manifest.json",
                context.edition_dir / "layout-plan.json",
                *design_inputs,
            ),
        )

    def pdf(context: StageContext) -> StageResult:
        html_path = context.edition_dir / "edition.html"
        path = render_pdf(html_path, context.edition_dir / f"DRAGON-{context.edition_date}.pdf")
        active_count = sum(
            item["status"] == "ACTIVE"
            for item in _load(context.edition_dir / "articles.json")["articles"]
        )
        expected_urls = tuple(
            url
            for item in _load(context.edition_dir / "articles.json")["articles"]
            if item["status"] == "ACTIVE"
            for url in item["source_urls"]
        )

        def inspect() -> dict:
            return validate_pdf(
                path,
                minimum_pages=active_count + 1,
                canonical_cover=context.edition_dir / "assets" / "cover.png",
                expected_source_urls=expected_urls,
                minimum_content_fill=0.55,
            )

        report = inspect()
        report, doctor = apply_layout_doctor(
            path,
            report,
            render=lambda line_height: render_pdf(html_path, path, line_height=line_height),
            inspect=inspect,
        )
        doctor_path = context.run_dir / "qa" / "layout-doctor.json"
        atomic_write_json(doctor_path, doctor)
        report_path = context.run_dir / "qa" / "pdf.json"
        atomic_write_json(report_path, report)
        if report["status"] != "PASS":
            raise StageFailure(
                "PDF_QA_FAILED", "; ".join(report["issues"]),
                outputs=(path, report_path, doctor_path),
            )
        contact_sheet = build_pdf_contact_sheet(
            path, context.run_dir / "qa" / "pdf-contact-sheet.png"
        )
        visual_report = validate_pdf_visuals(
            report,
            contact_sheet,
            _load(context.edition_dir / "layout-plan.json"),
            minimum_content_fill=0.55,
        )
        visual_path = context.run_dir / "qa" / "pdf-visual.json"
        atomic_write_json(visual_path, visual_report)
        if visual_report["status"] != "PASS":
            raise StageFailure(
                "PDF_VISUAL_QA_FAILED", "; ".join(visual_report["issues"]),
                outputs=(path, report_path, doctor_path, contact_sheet, visual_path),
            )
        return StageResult(
            (path, report_path, doctor_path, contact_sheet, visual_path),
            inputs=(
                context.edition_dir / "edition.html",
                context.edition_dir / "print-v5.css",
                context.edition_dir / "assets" / "cover.png",
                context.edition_dir / "articles.json",
                context.edition_dir / "layout-plan.json",
            ),
        )

    def epub(context: StageContext) -> StageResult:
        articles_value = [item for item in _load(context.edition_dir / "articles.json")["articles"] if item["status"] == "ACTIVE"]
        path = build_epub(context.edition_dir / f"DRAGON-{context.edition_date}.epub", context.edition_date, articles_value, context.edition_dir / "assets" / "cover.png", mode=provider.mode)
        report = validate_epub(
            path,
            canonical_cover=context.edition_dir / "assets" / "cover.png",
            expected_article_ids=tuple(item["id"] for item in articles_value),
            expected_source_urls=tuple(
                url for item in articles_value for url in item["source_urls"]
            ),
        )
        report_path = context.run_dir / "qa" / "epub.json"
        atomic_write_json(report_path, report)
        if report["status"] != "PASS":
            raise StageFailure("EPUB_QA_FAILED", "; ".join(report["issues"]), outputs=(path, report_path))
        raw_epubcheck_path = context.run_dir / "qa" / "epubcheck-raw.json"
        epubcheck_path = context.run_dir / "qa" / "epubcheck.json"
        jar = resolve_epubcheck_jar(context.root)
        if synthetic and not jar.is_file():
            epubcheck_report = {
                "status": "NOT_RUN",
                "validator": "W3C_EPUBCHECK",
                "reason": "isolated synthetic fixture root has no EPUBCheck distribution",
            }
            atomic_write_json(raw_epubcheck_path, {"status": "NOT_RUN"})
        else:
            try:
                epubcheck_report = run_epubcheck(
                    context.root, path, raw_epubcheck_path
                )
            except EPUBCheckError as exc:
                raise StageFailure(exc.code, exc.detail, outputs=(path, report_path)) from exc
        atomic_write_json(epubcheck_path, epubcheck_report)
        if epubcheck_report["status"] == "FAIL":
            raise StageFailure(
                "EPUBCHECK_FAILED",
                f"fatal={epubcheck_report['fatal_count']} errors={epubcheck_report['error_count']}",
                outputs=(path, report_path, raw_epubcheck_path, epubcheck_path),
            )
        return StageResult(
            (path, report_path, raw_epubcheck_path, epubcheck_path),
            inputs=(
                context.edition_dir / "articles.json",
                context.edition_dir / "assets" / "cover.png",
            ),
        )

    def final_qa(context: StageContext) -> StageResult:
        plan = _load(context.edition_dir / "edition-plan.json")
        pdf_report = _load(context.run_dir / "qa" / "pdf.json")
        epub_report = _load(context.run_dir / "qa" / "epub.json")
        epubcheck_report = _load(context.run_dir / "qa" / "epubcheck.json")
        pdf_visual_report = _load(context.run_dir / "qa" / "pdf-visual.json")
        arabic_report = _load(context.run_dir / "qa" / "arabic-language.json")
        editorial_report = _load(
            context.run_dir / "editorial" / "chief-editor-report.json"
        )
        factcheck_report_value = _load(context.run_dir / "factcheck" / "report.json")
        cover_brief = _load(context.edition_dir / "cover-brief.json")
        layout_plan = _load(context.edition_dir / "layout-plan.json")
        decisions = _load(context.edition_dir / "articles.json")["articles"]
        active = sum(item["status"] == "ACTIVE" for item in plan["section_inventory"])
        issues = []
        if active + sum(item["status"] == "SKIPPED" for item in plan["section_inventory"]) != len(SECTION_HEADINGS):
            issues.append("SECTION_INVENTORY_INCOMPLETE")
        for label, report in (
            ("EDITORIAL", editorial_report),
            ("FACTCHECK", factcheck_report_value),
            ("PDF", pdf_report),
            ("PDF_VISUAL", pdf_visual_report),
            ("EPUB", epub_report),
            ("ARABIC", arabic_report),
        ):
            if report["status"] != "PASS":
                issues.append(f"{label}_NOT_PASS")
        if epubcheck_report["status"] != "PASS" and not (
            synthetic and epubcheck_report["status"] == "NOT_RUN"
        ):
            issues.append("EPUBCHECK_NOT_PASS")
        if (
            cover_brief.get("cover_status") not in {"COVER_GENERATED", "COVER_FALLBACK"}
            or not cover_brief.get("accepted")
        ):
            issues.append("COVER_NOT_ACCEPTED")
        issues.extend(validate_cover_brief(
            cover_brief,
            {item["id"] for item in decisions if item.get("status") == "ACTIVE"},
            expected_date=context.edition_date,
            final=True,
        ))
        issues.extend(validate_layout_plan(layout_plan, decisions))
        continuity_path = context.edition_dir / "continuity.json"
        atomic_write_json(
            continuity_path,
            build_snapshot(context.edition_date, provider.mode, decisions),
        )
        evolution_path = context.root / "evolution" / "reports" / f"{context.edition_date}.json"
        atomic_write_json(
            evolution_path,
            build_evolution_report(
                context.root,
                context.edition_date,
                provider.mode,
                articles=decisions,
                source_intelligence=_load(
                    context.run_dir / "source-intelligence" / "report.json"
                ),
                claim_graph=_load(context.run_dir / "evidence" / "claim-graph.json"),
                science_report=_load(
                    context.run_dir / "science" / "integrity-report.json"
                ),
                layout_plan=layout_plan,
                pdf_report=pdf_report,
                epub_report=epub_report,
            ),
        )
        source_artifacts = [
            context.edition_dir / "edition.md",
            context.edition_dir / "edition.html",
            context.edition_dir / "edition-plan.json",
            context.edition_dir / "articles.json",
            context.edition_dir / "sources.json",
            context.edition_dir / "cover-brief.json",
            context.edition_dir / "assets-manifest.json",
            context.edition_dir / "layout-plan.json",
            context.edition_dir / f"DRAGON-{context.edition_date}.pdf",
            context.edition_dir / f"DRAGON-{context.edition_date}.epub",
            context.edition_dir / "assets" / "cover.png",
            context.edition_dir / "assets" / "hero-art.png",
            context.run_dir / "qa" / "layout-doctor.json",
            context.run_dir / "qa" / "pdf-contact-sheet.png",
            context.run_dir / "qa" / "pdf-visual.json",
            context.run_dir / "qa" / "epubcheck-raw.json",
            context.run_dir / "qa" / "epubcheck.json",
            evolution_path,
        ]
        artifacts = source_artifacts + [continuity_path]
        report = {
            "status": "PASS" if not issues else "FAIL",
            "mode": provider.mode,
            "active_sections": active,
            "editorial_status": editorial_report["status"],
            "factcheck_status": factcheck_report_value["status"],
            "arabic_status": arabic_report["status"],
            "pdf_status": pdf_report["status"],
            "pdf_visual_status": pdf_visual_report["status"],
            "pdf_human_review_status": pdf_visual_report["human_review_status"],
            "epub_status": epub_report["status"],
            "epubcheck_status": epubcheck_report["status"],
            "cover_status": cover_brief.get("cover_status"),
            "layout_status": "PASS" if not validate_layout_plan(layout_plan, decisions) else "FAIL",
            "issues": issues,
            **artifact_manifest(artifacts, context.root, mode=provider.mode),
        }
        report_path = context.edition_dir / "final-qa.json"
        atomic_write_json(report_path, report)
        manifest_path = context.edition_dir / "manifest.json"
        atomic_write_json(manifest_path, artifact_manifest(artifacts + [report_path], context.root, mode=provider.mode))
        if issues:
            raise StageFailure("FINAL_QA_FAILED", "; ".join(issues), outputs=(report_path, manifest_path))
        return StageResult(
            (report_path, manifest_path),
            metadata={"state_updates": {"publication_status": "COMPLETE"}},
            inputs=tuple(source_artifacts)
            + (
                context.run_dir / "qa" / "pdf.json",
                context.run_dir / "qa" / "epub.json",
                context.run_dir / "qa" / "arabic-language.json",
                context.run_dir / "editorial" / "chief-editor-report.json",
                context.run_dir / "factcheck" / "report.json",
            ),
        )

    def github_archive(context: StageContext) -> StageResult:
        receipt = context.run_dir / "archive-receipt.json"
        manifest_path = context.edition_dir / "manifest.json"
        try:
            result = archive_provider.archive(context.root, context.edition_dir, context.edition_date)
        except ArchiveError as exc:
            raise StageFailure(exc.code, exc.detail) from exc
        atomic_write_json(
            receipt,
            {
                "schema_version": 5,
                "stage": "github_archive",
                "mode": provider.mode,
                "edition_date": context.edition_date,
                "runtime_fingerprint": runtime_fingerprint(context.root),
                "publication_status": "COMPLETE",
                "manifest_sha256": sha256_file(manifest_path),
                **result,
            },
        )
        status = result["status"]
        return StageResult(
            (receipt,),
            status=status,
            metadata={"state_updates": {"archive_status": status}},
            inputs=(manifest_path,),
        )

    def whatsapp_delivery(context: StageContext) -> StageResult:
        receipt = context.run_dir / "delivery-receipt.json"
        pdf_path = context.edition_dir / f"DRAGON-{context.edition_date}.pdf"
        prior = None
        if receipt.is_file():
            try:
                prior = _load(receipt)
            except (OSError, json.JSONDecodeError):
                prior = None
        try:
            plan = _load(context.edition_dir / "edition-plan.json")
            decisions = _load(context.edition_dir / "articles.json")["articles"]
            ranked = plan.get("front_page_article_ids", [])
            headlines_by_id = {
                item["id"]: item["headline"]
                for item in decisions
                if item.get("status") == "ACTIVE"
            }
            lead_headlines = tuple(
                headlines_by_id[article_id]
                for article_id in ranked
                if article_id in headlines_by_id
            )
            result = whatsapp_provider.send(
                pdf_path,
                context.edition_date,
                prior,
                lead_headlines,
            )
        except WhatsAppError as exc:
            outputs = ()
            if exc.partial_receipt:
                atomic_write_json(
                    receipt,
                    {
                        "schema_version": 5,
                        "stage": "whatsapp_delivery",
                        "mode": provider.mode,
                        "edition_date": context.edition_date,
                        "runtime_fingerprint": runtime_fingerprint(context.root),
                        "publication_status": "COMPLETE",
                        **exc.partial_receipt,
                    },
                )
                outputs = (receipt,)
            raise StageFailure(exc.code, str(exc), outputs=outputs) from exc
        atomic_write_json(
            receipt,
            {
                "schema_version": 5,
                "stage": "whatsapp_delivery",
                "mode": provider.mode,
                "edition_date": context.edition_date,
                "runtime_fingerprint": runtime_fingerprint(context.root),
                "publication_status": "COMPLETE",
                **result,
            },
        )
        status = result["status"]
        return StageResult(
            (receipt,),
            status=status,
            metadata={"state_updates": {"delivery_status": status}},
            inputs=(
                pdf_path,
                context.edition_dir / "edition-plan.json",
                context.edition_dir / "articles.json",
            ),
        )

    preflight = synthetic_preflight_stage() if synthetic else preflight_stage()
    return [
        preflight,
        _json_stage("source_monitoring", ("preflight",), source_monitoring),
        _json_stage("research", ("source_monitoring",), research),
        _json_stage("source_intelligence", ("research",), source_intelligence),
        _json_stage("research_planning", ("source_intelligence",), research_planning),
        _json_stage("deep_research", ("research_planning",), deep_research),
        _json_stage("deep_research_execution", ("deep_research",), deep_research_execution),
        _json_stage("research_recovery", ("deep_research_execution",), research_recovery),
        _json_stage("article_generation", ("research_recovery",), articles),
        _json_stage("claim_evidence_graph", ("article_generation",), claim_evidence_graph),
        _json_stage("media_critic", ("claim_evidence_graph",), media_critic),
        _json_stage("science_integrity", ("media_critic",), science_integrity),
        _json_stage("investigation_engine", ("science_integrity",), investigation_engine),
        _json_stage("adversarial_review", ("investigation_engine",), adversarial),
        _json_stage("factcheck", ("adversarial_review",), factcheck),
        _json_stage("chief_editor", ("factcheck",), chief_editor),
        _json_stage("arabic_language_qa", ("chief_editor",), arabic_qa),
        _json_stage("cover_direction", ("arabic_language_qa",), cover_direction),
        _json_stage("cover", ("cover_direction",), cover),
        _json_stage("layout_direction", ("cover",), layout_direction),
        _json_stage("publication_source", ("layout_direction",), publication_source),
        _json_stage("pdf", ("publication_source",), pdf),
        _json_stage("epub", ("publication_source",), epub),
        _json_stage("final_qa", ("pdf", "epub"), final_qa),
        _json_stage("github_archive", ("final_qa",), github_archive),
        _json_stage("whatsapp_delivery", ("final_qa",), whatsapp_delivery),
    ]
