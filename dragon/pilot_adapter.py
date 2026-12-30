"""Pilot-only direct-fetch adapter: no browser, search, provider or fallback."""
from __future__ import annotations

from dragon.deep_research_executor import FETCH_ACTIONS, ResearchExecutorError
from dragon.discovery import DiscoveryError, fetch_and_extract_source
from dragon.pilot_evidence import PilotEvidenceError
from dragon.pilot_transport import PilotTransport


class PilotResearchAdapter:
    def __init__(self, transport: PilotTransport):
        self.transport = transport

    def execute(self, action: dict) -> list[dict]:
        if (action.get("action_type") not in FETCH_ACTIONS or not action.get("target")
                or action.get("extraction_route") == "DYNAMIC"):
            raise ResearchExecutorError("PILOT_ACTION_ADAPTER_UNAVAILABLE")
        capsule = {}

        def guarded(url, timeout, maximum):
            response, reference, captures = self.transport.fetch(url, timeout, maximum)
            capsule.update(reference=reference, captures=captures)
            return response

        guarded._accounts_acquisition = type(self.transport) is PilotTransport

        try:
            result = fetch_and_extract_source(str(action["target"]), timeout_seconds=action["timeout_seconds"],
                                              transport=guarded, fallback_extractor=None, dynamic_only=False)
            text = result.get("text")
            if not isinstance(text, str) or not text:
                raise PilotEvidenceError("EXTRACTED_TEXT_INVALID")
            lines = text.splitlines()
            line_index = next(index for index, line in enumerate(lines, 1) if line)
            fields = result.get("structured_fields") or {}
            pages = [page for page in fields.get("pdf_pages", []) if page.get("text", "").strip()]
            bound = self.transport.store.bind_extraction(capsule["reference"], text=text, pages=pages,
                passages=[{"text": lines[line_index - 1], "locator": {"line": line_index}}])
            result["pilot_capsule"] = bound
            result["pilot_response_captures"] = capsule["captures"]
            return [result]
        except (DiscoveryError, PilotEvidenceError) as exc:
            failed = {"result_type": "DEAD_END", "reason": getattr(exc, "code", str(exc)),
                      "detail": str(getattr(exc, "detail", str(exc)))[:500]}
            # HTTP error bodies are intentionally not extracted, but their
            # verified response capsule remains linked to the dead-end record.
            if capsule.get("reference"):
                failed["pilot_response_capsule"] = capsule["reference"]
                failed["pilot_response_captures"] = capsule["captures"]
            return [failed]
