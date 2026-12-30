"""Explicit provider-backed, research-only acceptance boundary.

This module deliberately reuses the production research stages while making a
provider call an explicit, one-shot acceptance action.  It never includes an
editorial or publication stage.
"""

from __future__ import annotations

from copy import deepcopy
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import date, datetime
import json
from pathlib import Path
import subprocess
from typing import Any, Callable, Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo

from dragon.archive import (
    ArchiveError, DisabledGitArchiveProvider, LocalAcceptanceArchive,
    acceptance_archive_root, verify_acceptance_bundle,
    validate_durability_proof,
)
from dragon.config import load_local_config
from dragon.deep_research_executor import ResearchAdapter, discovery_adapter_from_config, searxng_search_adapter_from_config
from dragon.orchestrator import Orchestrator
from dragon.pipeline import build_stage_definitions
from dragon.providers import LocalCommandEditorialProvider, ProviderError
from dragon.redaction import redact_text
from dragon.research_acceptance import (
    FORBIDDEN_STAGES,
    PROVIDER_RESEARCH_ACCEPTANCE_MODE,
    RESEARCH_ACCEPTANCE_STAGES,
    TECHNICAL_PROVIDER_RESEARCH_ACCEPTANCE_MODE,
    ResearchAcceptanceError,
    _acceptance_preflight_stage,
    audit_acceptance_environment,
    build_fresh_research_seed,
)
from dragon.state import EXECUTION_MODE_FRESH, atomic_write_json, sha256_file
from dragon.whatsapp import DisabledWhatsAppProvider


class ResearchProvider(Protocol):
    mode: str

    def research(self, edition_date: str, continuity: dict | None = None) -> dict: ...


@dataclass
class OneShotProviderResearch:
    """Capture one provider research call without giving it execution control."""

    delegate: ResearchProvider
    artifact_dir: Path
    run_id: str
    timezone: str
    call_limit: int = 1
    calls: int = 0
    artifact_checkpoint: Callable[[], None] | None = None
    implementation_root: Path | None = None

    @property
    def mode(self) -> str:
        return self.delegate.mode

    @property
    def available(self) -> bool:
        return bool(getattr(self.delegate, "available", True))

    def articles(self, research: dict) -> list[dict]:
        raise AssertionError("provider-backed research acceptance cannot generate articles")

    def _identity(self) -> dict[str, Any]:
        command = getattr(self.delegate, "command", None)
        return {
            "adapter_class": type(self.delegate).__name__,
            "mode": getattr(self.delegate, "mode", None),
            "command": list(command) if isinstance(command, tuple) else command,
        }

    def _write_invocation(self, value: dict[str, Any]) -> None:
        atomic_write_json(self.artifact_dir / "invocation.json", value)
        if self.artifact_checkpoint is not None:
            self.artifact_checkpoint()

    def research(self, edition_date: str, continuity: dict | None = None) -> dict:
        if self.implementation_root is not None:
            from dragon.isolated_acceptance import current_identity, is_linked_worktree, revalidate_active
            if is_linked_worktree(self.implementation_root) and current_identity(self.implementation_root) is None:
                raise ProviderError("ISOLATED_IDENTITY_REQUIRED", "Linked worktree provider calls require the explicit manifest")
            revalidate_active(self.implementation_root)
            from dragon.acceptance_window import active_window, revalidate_window
            if is_linked_worktree(self.implementation_root) and active_window(self.implementation_root) is None:
                raise ProviderError("OWNER_ACCEPTANCE_AUTHORIZATION_REQUIRED", "Linked worktree research requires a contained single-use owner attempt")
            revalidate_window(self.implementation_root, before_provider=True)
        if self.calls >= self.call_limit or (self.artifact_dir / "invocation.json").exists():
            raise ProviderError(
                "PROVIDER_RESEARCH_CALL_LIMIT_EXCEEDED",
                "provider-backed research acceptance permits exactly one research() call",
            )
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        requested_at = datetime.now(ZoneInfo(self.timezone)).isoformat()
        request = {
            "schema_version": 1,
            "run_id": self.run_id,
            "provider_call_index": 1,
            "requested_at": requested_at,
            "edition_date": edition_date,
            "provider": self._identity(),
            "provider_input": deepcopy(continuity or {}),
        }
        request_path = self.artifact_dir / "request.json"
        atomic_write_json(request_path, request)
        self._write_invocation({**request, "status": "ARMED", "provider_calls": 0})
        prepare = getattr(self.delegate, "prepare_research_request", None)
        if callable(prepare):
            try:
                prepared = prepare(edition_date, continuity)
            except Exception as exc:
                self._write_invocation({**request, "status": "BLOCKED_PRE_PROVIDER", "provider_calls": 0,
                    "error_code": getattr(exc, "code", type(exc).__name__),
                    "error_detail": redact_text(str(exc)), "diagnostics": getattr(exc, "diagnostics", {})})
                raise
            if prepared is not None:
                self._write_invocation({**request, "status": "ARMED", "provider_calls": 0,
                    "schema_preflight": prepared["schema_preflight"], "payload_preflight": prepared["payload_preflight"]})
        if self.implementation_root is not None:
            revalidate_active(self.implementation_root)
            revalidate_window(self.implementation_root, before_provider=True)
            from dragon.acceptance_window import active_window
            if active_window(self.implementation_root) is not None:
                gates = audit_live_provider_gates(self.implementation_root, self.delegate, edition_date,
                    continuity or {"edition_count": 0, "editions": []})
                atomic_write_json(self.artifact_dir / "live-gates.json", gates)
                if self.artifact_checkpoint is not None:
                    self.artifact_checkpoint()
                revalidate_active(self.implementation_root)
                revalidate_window(self.implementation_root, before_provider=True)
        raw_path = self.artifact_dir / "research.raw.json"
        self.calls += 1
        try:
            from contextlib import nullcontext
            from dragon.acquisition_accounting import active_ledger
            ledger = active_ledger()
            with ledger.provider_boundary() if ledger is not None else nullcontext():
                packet = self.delegate.research(edition_date, continuity)
            if self.implementation_root is not None:
                revalidate_active(self.implementation_root)
        except Exception as exc:
            client_error_path = self.artifact_dir / "research.client-error.json"
            client_error = json.loads(client_error_path.read_text(encoding="utf-8")) if client_error_path.is_file() else {}
            self._write_invocation(
                {
                    "schema_version": 1,
                    "status": "FAILED",
                    "run_id": self.run_id,
                    "provider_call_index": self.calls,
                    "requested_at": requested_at,
                    "responded_at": datetime.now(ZoneInfo(self.timezone)).isoformat(),
                    "provider": self._identity(),
                    "request": {"path": str(request_path), "sha256": sha256_file(request_path)},
                    "raw_response": (
                        {"path": str(raw_path), "sha256": sha256_file(raw_path)}
                        if raw_path.is_file()
                        else None
                    ),
                    "error_code": getattr(exc, "code", type(exc).__name__),
                    "failure_classification": client_error.get("classification") or (
                        "PROVIDER_REQUEST_SCHEMA_REJECTED_PRE_MODEL"
                        if "invalid_json_schema" in str(exc) else "PROVIDER_EXECUTION_OR_RESPONSE_FAILURE"),
                    "error_detail": redact_text(str(exc)),
                    "diagnostics": {**getattr(exc, "diagnostics", {}),
                                    **({"client_failure": client_error} if client_error else {})},
                }
            )
            raise
        if not raw_path.is_file():
            error = ProviderError(
                "PROVIDER_RAW_EVIDENCE_MISSING",
                "provider research returned without a raw response captured before normalization",
            )
            self._write_invocation(
                {
                    "schema_version": 1,
                    "status": "FAILED",
                    "run_id": self.run_id,
                    "provider_call_index": self.calls,
                    "requested_at": requested_at,
                    "responded_at": datetime.now(ZoneInfo(self.timezone)).isoformat(),
                    "provider": self._identity(),
                    "request": {"path": str(request_path), "sha256": sha256_file(request_path)},
                    "raw_response": None,
                    "error_code": error.code,
                }
            )
            raise error
        # A provider can describe an alleged source verification, but it has
        # not independently retrieved anything.  Clamp any supplied evidence
        # status before the ordinary source-intelligence stage sees it.
        # Executor-added sources retain their own validated provenance later.
        packet = deepcopy(packet)
        for source in packet.get("sources", []):
            if isinstance(source, dict):
                source["verification_status"] = "PROVIDER_REPORTED"
                source["evidence_relation"] = None
                source["directness"] = None
                source["provenance"] = None
        normalized_path = self.artifact_dir / "normalized-research-packet.json"
        atomic_write_json(normalized_path, packet)
        invocation = {
            "schema_version": 1,
            "status": "NORMALIZED",
            "run_id": self.run_id,
            "provider_call_index": self.calls,
            "requested_at": requested_at,
            "responded_at": datetime.now(ZoneInfo(self.timezone)).isoformat(),
            "provider": self._identity(),
            "request": {"path": str(request_path), "sha256": sha256_file(request_path)},
            "raw_response": {"path": str(raw_path), "sha256": sha256_file(raw_path)},
            "normalized_packet": {"path": str(normalized_path), "sha256": sha256_file(normalized_path)},
            "provider_reported_source_urls": [
                item.get("url") for item in packet.get("sources", [])
                if isinstance(item, dict) and isinstance(item.get("url"), str)
            ],
            "evidence_status": "PROVIDER_REPORTED_UNVERIFIED",
        }
        self._write_invocation(invocation)
        # The normal production research stage hash-binds the returned packet.
        # Retaining this pointer within it links that ordinary stage artifact to
        # the pre-normalization response without treating provider material as
        # independently verified evidence.
        packet["provider_research_acceptance_provenance"] = {
            "invocation_path": str(self.artifact_dir / "invocation.json"),
            "invocation_sha256": sha256_file(self.artifact_dir / "invocation.json"),
            "raw_response_sha256": invocation["raw_response"]["sha256"],
            "normalized_packet_sha256": invocation["normalized_packet"]["sha256"],
            "evidence_status": "PROVIDER_REPORTED_UNVERIFIED",
        }
        return packet


def _provider_preflight_stage(
    *,
    root: Path,
    seed: dict[str, Any],
    run_id: str,
    service_probe: Callable[[dict[str, Any]], dict[str, Any]] | None,
    technical_validation: bool,
    preflight_now: datetime | None,
):
    stage = _acceptance_preflight_stage(
        root=root,
        seed=seed,
        run_id=run_id,
        service_probe=service_probe,
        technical_validation=technical_validation,
        preflight_now=preflight_now,
    )

    def run(context):
        result = stage.runner(context)
        path = context.run_dir / "preflight.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        value.update(
            {
                "mode": seed["research_acceptance_seed"]["mode"],
                "provider_requirement": "EXPLICIT_PROVIDER_RESEARCH_AUTHORIZATION",
                "provider_authorization": "AUTHORIZED_ONE_RESEARCH_CALL_ONLY",
                "production_preflight": "NOT_RUN_AND_UNMODIFIED",
            }
        )
        from dragon.acceptance_window import active_window
        window = active_window(root)
        if window is not None:
            value["mode"] = window["mode"]
        atomic_write_json(path, value)
        return result

    from dragon.stages import StageDefinition

    return StageDefinition("preflight", (), run)


def build_provider_research_acceptance_orchestrator(
    *,
    root: Path,
    edition_date: str,
    provider: ResearchProvider,
    provider_authorized: bool,
    run_id: str | None = None,
    research_adapter: ResearchAdapter | None = None,
    service_probe: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    technical_validation: bool = False,
    created_at: str | None = None,
    preflight_now: datetime | None = None,
    use_lock: bool = True,
    artifact_checkpoint: Callable[[], None] | None = None,
) -> Orchestrator:
    """Create a fresh provider-backed run containing only research stages."""
    if not provider_authorized:
        raise ResearchAcceptanceError(
            "PROVIDER_RESEARCH_AUTHORIZATION_REQUIRED",
            "pass explicit provider-backed research authorization before any provider call",
        )
    if technical_validation and (created_at is not None or preflight_now is not None):
        raise ResearchAcceptanceError(
            "TECHNICAL_ACCEPTANCE_TIME_OVERRIDE_FORBIDDEN",
            "technical provider acceptance records its actual local execution time",
        )
    root = root.resolve()
    config = load_local_config(root)
    timezone = str(config["timezone"])
    from dragon.acceptance_window import active_window
    window = active_window(root)
    normalized_date = date.fromisoformat(edition_date).isoformat()
    mode = (
        TECHNICAL_PROVIDER_RESEARCH_ACCEPTANCE_MODE
        if technical_validation
        else PROVIDER_RESEARCH_ACCEPTANCE_MODE
    )
    identifier = run_id or f"provider-research-acceptance-{uuid4()}"
    run_dir = root / "daily-runs" / normalized_date / "runs" / identifier
    if run_dir.exists():
        raise ResearchAcceptanceError("FRESH_ACCEPTANCE_RUN_EXISTS", str(run_dir))
    seed = build_fresh_research_seed(
        root=root,
        edition_date=normalized_date,
        timezone=timezone,
        run_id=identifier,
        created_at=created_at,
        acceptance_mode=mode,
    )
    # The production adapter captures its raw response before normalization.
    # Rebinding only its acceptance capture directory keeps that immutable raw
    # material inside this fresh run without changing provider configuration.
    capture_provider = (
        replace(provider, capture_directory=run_dir / "provider-research")
        if isinstance(provider, LocalCommandEditorialProvider)
        else provider
    )
    if window is not None and isinstance(capture_provider, LocalCommandEditorialProvider):
        capture_provider = replace(capture_provider, timeout_seconds=min(
            capture_provider.timeout_seconds, window["provider_timeout_seconds"]))
    guarded_provider = OneShotProviderResearch(
        delegate=capture_provider,
        artifact_dir=run_dir / "provider-research",
        run_id=identifier,
        timezone=timezone,
        artifact_checkpoint=artifact_checkpoint,
        implementation_root=root,
    )
    adapter = research_adapter or discovery_adapter_from_config(root)
    from dragon.isolated_acceptance import current_identity, revalidate_active
    if current_identity(root) is not None:
        class AuthorizedResearchAdapter:
            def __getattr__(self, name):
                return getattr(adapter, name)

            def execute(self, action):
                revalidate_active(root)
                result = adapter.execute(action)
                revalidate_active(root)
                return result
        effective_adapter = AuthorizedResearchAdapter()
    else:
        effective_adapter = adapter
    definitions = build_stage_definitions(
        guarded_provider,
        archive_provider=DisabledGitArchiveProvider(),
        whatsapp_provider=DisabledWhatsAppProvider(),
        research_adapter=effective_adapter,
    )
    selected = [definition for definition in definitions if definition.name in RESEARCH_ACCEPTANCE_STAGES]
    if tuple(definition.name for definition in selected) != RESEARCH_ACCEPTANCE_STAGES:
        raise ResearchAcceptanceError("ACCEPTANCE_STAGE_BOUNDARY_INVALID", "production research stage registry changed")
    selected[0] = _provider_preflight_stage(
        root=root,
        seed=seed,
        run_id=identifier,
        service_probe=service_probe,
        technical_validation=technical_validation,
        preflight_now=preflight_now,
    )
    if window is not None:
        from dragon.stages import StageFailure
        from dragon.isolated_acceptance import IsolatedAcceptanceError
        def bound_stage(definition):
            def run(context):
                try:
                    revalidate_active(root)
                    result = definition.runner(context)
                    revalidate_active(root)
                    return result
                except IsolatedAcceptanceError as exc:
                    raise StageFailure(exc.code, str(exc)) from exc
            return replace(definition, runner=run)
        selected = [bound_stage(definition) for definition in selected]
    orchestrator = Orchestrator(
        root=root,
        edition_date=normalized_date,
        timezone=timezone,
        stages=selected,
        execution_mode=EXECUTION_MODE_FRESH,
        run_id=identifier,
        source_attempt_id=f"provider-research-acceptance:{identifier}",
        use_lock=use_lock,
        target_deadline=None,
    )
    orchestrator.acceptance_mode = window["mode"] if window is not None else mode
    orchestrator.technical_validation = technical_validation
    orchestrator.provider_research = guarded_provider
    return orchestrator


def _validated_source_patches(run_dir: Path) -> list[dict[str, Any]]:
    """Return validated packet promotions separately from page acquisitions."""
    values: dict[str, dict[str, Any]] = {}
    for name in ("execution-report.json", "epoch-1-execution-report.json"):
        path = run_dir / "deep-research" / name
        if not path.is_file():
            continue
        report = json.loads(path.read_text(encoding="utf-8"))
        for job in report.get("jobs", []):
            for source in job.get("source_packet_patch", {}).get("sources", []):
                if isinstance(source, dict):
                    values[str(source.get("id") or source.get("url"))] = {
                        "url": source.get("url"),
                        "source_type": source.get("source_type"),
                        "verification_status": source.get("verification_status"),
                    }
    return list(values.values())


def acquisition_metrics(reports: list[dict], *, closed_recovery_needs: int = 0) -> dict:
    """Count distinct observed acquisition and qualification stages separately."""
    observations, patches = {}, {}
    for report in reports:
        for job in report.get("jobs", []):
            for observation in job.get("observations", []):
                observations[observation["observation_id"]] = observation
            for source in job.get("source_packet_patch", {}).get("sources", []):
                patches[source.get("id") or source.get("url")] = source
    pages = [o for o in observations.values() if o.get("extraction_status") in {"FETCHED", "RETRIEVED"}
             and o.get("url") and o.get("content_hash") and o.get("extracted_text")]
    independent = {o["url"]:o for o in pages
                   if (o.get("source_role_resolution") or {}).get("evidence_role") == "INDEPENDENT"
                   and (o.get("source_role_resolution") or {}).get("independence_state") == "INDEPENDENT_ORIGINAL_REPORTING"}
    return {"counts": {
        "successfully_acquired_pages": len(pages),
        "independently_identified_sources": len(independent),
        "validated_source_patches": len(patches),
        "potential_primary_evidence": sum(o.get("observation_class") == "POTENTIAL_EVIDENCE" and (o.get("source_role_resolution") or {}).get("evidence_role") == "PRIMARY" for o in pages),
        "validated_evidence": sum(o.get("validation_state") == "VALIDATED_EVIDENCE" for o in pages),
        "closed_recovery_needs": closed_recovery_needs,
    }, "successfully_acquired_pages": [{"observation_id":o["observation_id"], "url":o["url"], "content_hash":o["content_hash"]} for o in pages],
       "independently_identified_sources": [{"url":o["url"], "observation_id":o["observation_id"], "source_type":"independent"} for o in independent.values()]}


def _acquisition_metrics(run_dir: Path) -> dict:
    reports = [json.loads(path.read_text(encoding="utf-8")) for name in ("execution-report.json", "epoch-1-execution-report.json")
               if (path := run_dir / "deep-research" / name).is_file()]
    yield_path = run_dir / "deep-research" / "yield-report.json"
    closed = json.loads(yield_path.read_text(encoding="utf-8")).get("recovery_needs_closed", 0) if yield_path.is_file() else 0
    return acquisition_metrics(reports, closed_recovery_needs=closed)


def write_provider_research_acceptance_report(orchestrator: Orchestrator, state: dict[str, Any]) -> Path:
    """Report persisted research result without translating it into publication success."""
    run_dir = orchestrator.store.run_dir
    stages = state.get("stages", {})
    recovery = stages.get("research_recovery", {})
    if recovery.get("status") == "COMPLETE":
        verdict = "RESEARCH_ACCEPTANCE_COMPLETE"
    elif recovery.get("error_code") == "RESEARCH_RECOVERY_REQUIRED":
        verdict = "RESEARCH_RECOVERY_REQUIRED"
    else:
        verdict = "RESEARCH_ACCEPTANCE_BLOCKED"
    invocation_path = run_dir / "provider-research" / "invocation.json"
    invocation = json.loads(invocation_path.read_text(encoding="utf-8")) if invocation_path.is_file() else None
    preflight_path = run_dir / "preflight.json"
    acquisition = _acquisition_metrics(run_dir)
    report = {
        "schema_version": 1,
        "mode": orchestrator.acceptance_mode,
        "verdict": verdict,
        "not_production_readiness": True,
        "on_time_production_readiness": "NOT_APPLICABLE_ISOLATED_ACCEPTANCE" if getattr(orchestrator, "isolated_acceptance_evidence", None) else ("NOT_APPLICABLE_TECHNICAL_VALIDATION" if orchestrator.technical_validation else "NOT_EVALUATED"),
        "production_deadline_status": (json.loads(preflight_path.read_text(encoding="utf-8")) if preflight_path.is_file() else {}).get("production_deadline_status", "NOT_EVALUATED"),
        "edition_date": orchestrator.edition_date,
        "timezone": orchestrator.timezone,
        "run_id": orchestrator.store.run_id,
        "source_attempt_id": state.get("source_attempt_id"),
        "execution_mode": state.get("execution_mode"),
        "publication_status": state.get("publication_status"),
        "run_result": state.get("run_result"),
        "provider_research_calls": orchestrator.provider_research.calls,
        "provider_call_limit": orchestrator.provider_research.call_limit,
        "provider_invocation": invocation,
        "isolated_acceptance": getattr(orchestrator, "isolated_acceptance_evidence", None),
        "independently_retrieved_sources": acquisition["independently_identified_sources"],
        "validated_source_patches": _validated_source_patches(run_dir),
        "successfully_acquired_pages": acquisition["successfully_acquired_pages"],
        "acquisition_counts": acquisition["counts"],
        "allowed_stages": list(RESEARCH_ACCEPTANCE_STAGES),
        "forbidden_stages_absent": sorted(FORBIDDEN_STAGES - set(stages)),
        "stage_statuses": {name: record.get("status") for name, record in stages.items()},
        "recovery_error_code": recovery.get("error_code"),
    }
    path = run_dir / "provider-research-acceptance-report.json"
    atomic_write_json(path, report)
    return path


def audit_live_provider_gates(root: Path, provider: ResearchProvider, edition_date: str | None = None, continuity: dict | None = None) -> dict:
    """Pre-call checks use search and CLI authentication, never AI generation."""
    try:
        containers = subprocess.run(["docker", "ps", "--filter", "publish=8088", "--format", "{{.ID}}"],
            capture_output=True, text=True, timeout=20, check=True).stdout.splitlines()
        if not containers:
            raise ValueError("no running container publishes the required local port 8088")
        runtime = json.loads(subprocess.run(["docker", "inspect", containers[0]],
            capture_output=True, text=True, timeout=20, check=True).stdout)[0]
        health = runtime["State"].get("Health", {}).get("Status")
        if not runtime["State"]["Running"] or health in {"unhealthy", "starting"}:
            raise ValueError("local SearXNG runtime is unhealthy")
        adapter = searxng_search_adapter_from_config(root / "config" / "general-search.yaml")
        if adapter is None or adapter.base_url != "http://127.0.0.1:8088":
            raise ValueError("required private search adapter is unavailable")
        query = "Maroc service public avis officiel"
        results = adapter.execute({"action_type": "SEARCH_DISCOVERY", "query": query})
        parsed = [item for item in results if item.get("result_type") == "LEAD"]
        if not parsed:
            diagnostics = []
            for item in results[:8]:
                if item.get("result_type") != "DEAD_END":
                    continue
                counts = item.get("backend_counts") if isinstance(item.get("backend_counts"), dict) else {}
                diagnostics.append({
                    "reason": str(item.get("reason") or "UNKNOWN")[:80],
                    "diagnostic": str(item.get("diagnostic") or "UNKNOWN")[:80],
                    "backend_counts": {
                        key: value for key, value in counts.items()
                        if key in {"raw_results", "parsed_results", "filtered_results"}
                        and isinstance(value, int) and not isinstance(value, bool)
                    },
                    "upstream_errors": [
                        {"engine": str(error.get("engine") or "UNKNOWN")[:64],
                         "failure_class": str(error.get("failure_class") or "UPSTREAM_ERROR")[:32]}
                        for error in item.get("upstream_errors", [])[:16]
                        if isinstance(error, dict)
                    ] if isinstance(item.get("upstream_errors"), list) else [],
                })
            raise ValueError(
                "DRAGON adapter parsed no bounded real search result; "
                f"search_diagnostics={json.dumps(diagnostics, sort_keys=True, separators=(',', ':'))}"
            )
        config = load_local_config(root)
        from dragon.provider_targeting import build_research_targeting
        edition_date = edition_date or datetime.now(ZoneInfo(config["timezone"])).date().isoformat()
        prepare = getattr(provider, "prepare_research_request", None)
        if not callable(prepare):
            raise ValueError("provider exposes no schema/payload preflight interface")
        if continuity is None:
            continuity = {"edition_count": 0, "editions": [],
                "research_targeting": build_research_targeting(edition_date, config["editorial_readiness"])}
        prepared = prepare(edition_date, continuity)
        if prepared is None or prepared["status"] != "PASS":
            raise ValueError("production schema/payload preflight did not pass")
        provider_health = provider.healthcheck()
    except Exception as exc:
        raise ResearchAcceptanceError("BLOCKED_PRE_PROVIDER", redact_text(str(exc))) from exc
    return {
        "status": "PASS", "checked_at": datetime.now().astimezone().isoformat(),
        "searxng": {"status": "PASS", "container_id": runtime["Id"], "container": runtime["Name"], "health": health or "RUNNING_AND_HTTP_VERIFIED"},
        "search_adapter": {"status": "PASS", "query": query, "parsed_results": len(parsed), "maximum_results": adapter.maximum_results, "results": results},
        "provider_auth": provider_health, "provider_calls": 0,
        "provider_schema": prepared["schema_preflight"], "provider_payload": prepared["payload_preflight"],
        "one_call_limit": 1, "provider_retries": 0,
        "research_only": True, "editorial_enabled": False, "publication_enabled": False,
    }


def required_acceptance_artifacts(run_dir: Path, state: dict, calls: int) -> list[str]:
    required = ["state.json", "preflight.json", "provider-research-acceptance-report.json", "live-preflight.json"]
    if (run_dir / "owner-authorization.json").is_file():
        required.extend(["owner-authorization.json", "isolated-acceptance.json"])
    if calls:
        required.extend(["provider-research/request.json", "provider-research/research.request.json",
            "provider-research/invocation.json", "provider-research/research.raw.json"])
    invocation_path = run_dir / "provider-research" / "invocation.json"
    invocation = json.loads(invocation_path.read_text(encoding="utf-8")) if invocation_path.is_file() else {}
    if (run_dir / "provider-research/research.schema-preflight.json").is_file():
        required.extend(["provider-research/research.schema.json", "provider-research/research.schema-preflight.json",
            "provider-research/research.prepared-request.json", "provider-research/research.prompt.txt"])
        if calls:
            required.append("provider-research/research.client-invocation.json")
        if invocation.get("failure_classification") == "PROVIDER_REQUEST_SCHEMA_REJECTED_PRE_MODEL":
            required.append("provider-research/research.client-error.json")
    if invocation.get("status") == "NORMALIZED":
        required.append("provider-research/normalized-research-packet.json")
    stage_outputs = {
        "research": ["research/research-packet.json", "research/continuity-context.json"],
        "source_intelligence": ["source-intelligence/report.json"],
        "research_planning": ["research-planning/plan.json"],
        "deep_research": ["deep-research/state.json"],
        "deep_research_execution": ["deep-research/execution-report.json", "deep-research/scheduler-allocation.json"],
    }
    for stage, paths in stage_outputs.items():
        if state.get("stages", {}).get(stage, {}).get("status") == "COMPLETE":
            required.extend(paths)
    recovery = state.get("stages", {}).get("research_recovery", {})
    if recovery.get("status") == "COMPLETE" or recovery.get("error_code") == "RESEARCH_RECOVERY_REQUIRED":
        required.append("research-recovery/plan.json")
    if (run_dir / "deep-research" / "epoch-1-state.json").is_file():
        required.extend(["deep-research/epoch-1-state.json", "deep-research/epoch-1-inputs.json",
            "deep-research/epoch-1-scheduler-allocation.json", "deep-research/epoch-1-execution-report.json"])
    return sorted(set(required))


def run_provider_research_acceptance(**kwargs: Any) -> tuple[Orchestrator, dict[str, Any], Path]:
    """Validate isolated authorization before allocation, search or provider work."""
    from dragon.isolated_acceptance import (
        audit_live_isolated_readiness, isolated_context, is_linked_worktree, IsolatedAcceptanceError,
    )
    manifest = kwargs.pop("isolated_manifest", None)
    authorization = kwargs.pop("attempt_authorization", None)
    root = Path(kwargs["root"]).resolve()
    if manifest is None:
        if authorization is not None:
            raise ResearchAcceptanceError("ISOLATED_IDENTITY_REQUIRED", "Owner windows require an isolated identity manifest")
        if is_linked_worktree(root):
            raise ResearchAcceptanceError("ISOLATED_IDENTITY_REQUIRED", "Pass an explicit isolated acceptance manifest")
        return _run_provider_research_acceptance(**kwargs)
    try:
        if not kwargs.get("provider_authorized"):
            raise IsolatedAcceptanceError("PROVIDER_RESEARCH_AUTHORIZATION_REQUIRED", "Explicit provider research authorization required")
        if not kwargs.get("require_durable_archive"):
            raise IsolatedAcceptanceError("ISOLATED_DURABLE_ARCHIVE_REQUIRED", "Isolated acceptance requires durable proof and archival")
        if kwargs.get("technical_validation") or kwargs.get("preflight_now") is not None or kwargs.get("created_at") is not None:
            raise IsolatedAcceptanceError("ISOLATED_TECHNICAL_OVERRIDE_FORBIDDEN", "Isolated acceptance requires its real owner-approved execution window")
        readiness = audit_live_isolated_readiness(root, manifest)
        if not readiness["allows_new_trial"]:
            raise IsolatedAcceptanceError("ISOLATED_READINESS_BLOCKED", ", ".join(readiness["issues"]))
        from dragon.providers import editorial_provider_from_config
        configured_provider = editorial_provider_from_config(load_local_config(root), require_proven=False)
        if type(kwargs.get("provider")) is not LocalCommandEditorialProvider or kwargs["provider"] != configured_provider:
            raise IsolatedAcceptanceError("ISOLATED_PROVIDER_OVERRIDE_FORBIDDEN", "Provider must match the bound effective configuration")
        if any(kwargs.get(name) is not None for name in ("service_probe", "research_adapter", "artifact_checkpoint")):
            raise IsolatedAcceptanceError("ISOLATED_EXECUTION_OVERRIDE_FORBIDDEN", "Isolated acceptance cannot replace production adapters or probes")
        if kwargs.get("use_lock", True) is not True or {"resume", "retry_stage", "from_stage"} & set(kwargs):
            raise IsolatedAcceptanceError("ISOLATED_EXECUTION_OVERRIDE_FORBIDDEN", "Isolated attempts require locking and cannot resume or retry")
        if authorization is None:
            raise IsolatedAcceptanceError("OWNER_ACCEPTANCE_AUTHORIZATION_REQUIRED", "Pass a fresh single-use --attempt-authorization")
        from dragon.acceptance_window import worker_window, validate_browser_period
        with ExitStack() as stack:
            window = stack.enter_context(worker_window(root, manifest, authorization))
            if kwargs.get("run_id") not in (None, window["run_id"]) or kwargs["edition_date"] != window["edition_date"]:
                raise IsolatedAcceptanceError("ACCEPTANCE_ATTEMPT_INVALID", "Run and edition must match the exact owner-approved attempt")
            kwargs["run_id"] = window["run_id"]
            browser = readiness["evidence"]["isolated_acceptance"]["dynamic_browser"]
            validate_browser_period(json.loads(Path(browser["path"]).read_text(encoding="utf-8")), window)
            return _run_isolated_attempt(root, manifest, readiness, authorization, window, kwargs)
    except IsolatedAcceptanceError as exc:
        raise ResearchAcceptanceError(exc.code, str(exc)) from exc


def _run_isolated_attempt(root, manifest, readiness, authorization, window, kwargs):
    from dragon.isolated_acceptance import isolated_context, IsolatedAcceptanceError
    from dragon.acceptance_window import revalidate_window
    try:
        import re
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}", kwargs["run_id"]):
            raise IsolatedAcceptanceError("ISOLATED_RUN_PATH_INVALID", "Invalid run identity")
        normalized_date = date.fromisoformat(str(kwargs["edition_date"])).isoformat()
        run_dir = root / "daily-runs" / normalized_date / "runs" / kwargs["run_id"]
        if not run_dir.resolve().is_relative_to(root / "daily-runs") or run_dir.exists():
            raise IsolatedAcceptanceError("ISOLATED_RUN_PATH_INVALID", "A fresh confined run path is required")
        with isolated_context(root, manifest, allowed_run=run_dir,
                              evidence=readiness["evidence"]["isolated_acceptance"]):
            from dragon.isolated_acceptance import revalidate_active
            revalidate_active(root)
            revalidate_window(root, before_provider=True)
            kwargs["isolated_evidence"] = readiness["evidence"]["isolated_acceptance"]
            kwargs["isolated_evidence"]["owner_authorization"] = {
                "path": str(authorization), "sha256": sha256_file(Path(authorization)), "window": window}
            return _run_provider_research_acceptance(**kwargs)
    except IsolatedAcceptanceError as exc:
        raise ResearchAcceptanceError(exc.code, str(exc)) from exc


def _run_provider_research_acceptance(**kwargs: Any) -> tuple[Orchestrator, dict[str, Any], Path]:
    """Run one non-resumable, explicitly authorized provider research attempt."""
    if {"resume", "retry_stage", "from_stage"} & set(kwargs):
        raise ResearchAcceptanceError("FRESH_RUN_RESUME_OR_RETRY_UNSUPPORTED", "provider research acceptance only creates new run identities")
    if not kwargs.get("provider_authorized"):
        raise ResearchAcceptanceError("PROVIDER_RESEARCH_AUTHORIZATION_REQUIRED", "explicit provider-backed research authorization is required")
    root = Path(kwargs["root"]).resolve()
    edition_date = str(kwargs["edition_date"])
    run_id = str(kwargs.get("run_id") or f"provider-research-acceptance-{uuid4()}")
    preflight_now = kwargs.get("preflight_now")
    if kwargs.get("technical_validation") and preflight_now is not None:
        raise ResearchAcceptanceError("TECHNICAL_ACCEPTANCE_TIME_OVERRIDE_FORBIDDEN", "technical provider acceptance cannot override time")
    durable = kwargs.pop("require_durable_archive", False)
    destination = kwargs.pop("durable_archive_root", None)
    archive = None
    isolated_evidence = kwargs.pop("isolated_evidence", None)
    if durable:
        destination = acceptance_archive_root(root, destination)
        try:
            validate_durability_proof(root, destination)
            archive = LocalAcceptanceArchive(root=root, run_dir=root / "daily-runs" / edition_date / "runs" / run_id,
                run_id=run_id, edition_date=edition_date, destination=destination)
        except (OSError, KeyError, ValueError, ArchiveError) as exc:
            raise ResearchAcceptanceError("BLOCKED_PRE_PROVIDER", f"durable archive readiness: {exc}") from exc
    kwargs["root"] = root
    kwargs["run_id"] = run_id
    from dragon.acquisition_accounting import write_active_accounting
    accounting_directory = root / "daily-runs" / edition_date / "runs" / run_id
    if archive is not None:
        def checkpoint():
            write_active_accounting(accounting_directory)
            archive.snapshot()
        kwargs["artifact_checkpoint"] = checkpoint
    # Allocate the fresh state identity before schema diagnostics create files
    # in its run directory. Construction cannot invoke any stage/provider.
    orchestrator = build_provider_research_acceptance_orchestrator(**kwargs)
    write_active_accounting(accounting_directory)
    orchestrator.isolated_acceptance_evidence = isolated_evidence
    if isolated_evidence is not None:
        atomic_write_json(orchestrator.store.run_dir / "isolated-acceptance.json", isolated_evidence)
        owner = isolated_evidence.get("owner_authorization")
        if owner is not None:
            data = Path(owner["path"]).read_bytes()
            import hashlib
            if hashlib.sha256(data).hexdigest() != owner["sha256"]:
                raise ResearchAcceptanceError("ACCEPTANCE_AUTHORIZATION_CHANGED", "Owner consent changed before archival")
            with (orchestrator.store.run_dir / "owner-authorization.json").open("xb") as stream:
                stream.write(data)
    live_gates = None
    try:
        audit_acceptance_environment(root, edition_date=edition_date, run_id=run_id,
            service_probe=kwargs.get("service_probe"), now=preflight_now,
            technical_validation=bool(kwargs.get("technical_validation")))
        if archive is not None:
            from dragon.isolated_acceptance import revalidate_active
            revalidate_active(root)
            preflight_provider = (replace(kwargs["provider"], capture_directory=archive.run_dir / "provider-preflight")
                if isinstance(kwargs["provider"], LocalCommandEditorialProvider) else kwargs["provider"])
            from dragon.acceptance_window import active_window
            window = active_window(root)
            if window is not None and isinstance(preflight_provider, LocalCommandEditorialProvider):
                preflight_provider = replace(preflight_provider, timeout_seconds=min(
                    preflight_provider.timeout_seconds, window["provider_timeout_seconds"]))
            live_gates = audit_live_provider_gates(root, preflight_provider)
            live_gates["durable_archive"] = {"status": "PASS", "bundle": str(archive.bundle), "manifest_initialized": True}
    except Exception as exc:
        write_active_accounting(accounting_directory)
        if archive is not None:
            atomic_write_json(archive.run_dir / "live-preflight.json", {"status": "BLOCKED_PRE_PROVIDER", "run_id": run_id,
                "code": getattr(exc, "code", type(exc).__name__), "detail": redact_text(str(exc)), "provider_calls": 0})
            archive.finalize(required=["live-preflight.json"], provider_calls=0, run_result="BLOCKED_PRE_PROVIDER")
            raise ResearchAcceptanceError("BLOCKED_PRE_PROVIDER", f"{exc}; preserved at {archive.bundle}") from exc
        raise
    if archive is not None:
        atomic_write_json(archive.run_dir / "live-preflight.json", live_gates)
        archive.snapshot()
    try:
        state = orchestrator.run()
        write_active_accounting(accounting_directory)
        report = write_provider_research_acceptance_report(orchestrator, state)
        if archive is not None:
            invocation_path = archive.run_dir / "provider-research/invocation.json"
            invocation = json.loads(invocation_path.read_text(encoding="utf-8")) if invocation_path.is_file() else {}
            completeness = ("INCOMPLETE_PROVIDER_REJECTED_REQUEST"
                if invocation.get("failure_classification") == "PROVIDER_REQUEST_SCHEMA_REJECTED_PRE_MODEL" else None)
            try:
                archive.finalize(required=required_acceptance_artifacts(archive.run_dir, state, orchestrator.provider_research.calls),
                    provider_calls=orchestrator.provider_research.calls, run_result=state.get("run_result", "UNKNOWN"),
                    incompleteness_reason=completeness)
            except ArchiveError as exc:
                if exc.code != "ACCEPTANCE_BUNDLE_INCOMPLETE" or completeness is None:
                    raise
            verified = verify_acceptance_bundle(archive.bundle, require_complete=False)
            orchestrator.acceptance_artifact_durability = "PASS"
            orchestrator.acceptance_bundle_completeness = verified.get("acceptance_bundle_completeness", verified["completion_state"])
            orchestrator.acceptance_archive = archive.bundle
        return orchestrator, state, report
    except Exception:
        write_active_accounting(accounting_directory)
        if archive is not None and archive.manifest["completion_state"] not in {"COMPLETE", "INCOMPLETE"}:
            archive.snapshot()
        raise
