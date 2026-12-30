"""Explicit source-navigation authorization, checked inside ledger reservation.

No default approval, network access, provider calls or production route changes.
The caller supplies the approval reference, original proposal and captured seeds.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from dragon.pilot_request_ledger import PilotRequestError, validate_destination
from dragon.publication_navigation import exact_public_url, publication_link_candidates


def validate_head_destination(url: str, *, coverage: dict | None = None) -> None:
    """Resolve restrictions from the full registry, never health/selection hints.

    Additional caller routes may narrow access but cannot remove committed policy.
    Canonical identities only resolve restrictions; they never authorize a URL.
    The existing pilot/source policy interfaces authorize GET only.
    """
    from dragon.discovery import _encode_request_url
    from dragon.providers import SECTION_HEADINGS
    from dragon.source_coverage import load_source_coverage
    from dragon.source_intelligence import normalize_url

    registry = load_source_coverage(
        Path(__file__).resolve().parents[1] / "config/source-coverage.yaml",
        {section_id for section_id, _ in SECTION_HEADINGS})
    routes = [*registry.get("institution_routes", []),
              *(coverage or {}).get("institution_routes", [])]
    identity = normalize_url(_encode_request_url(url))
    if any(route.get("request_policy_required") and
           normalize_url(_encode_request_url(route["route_url"])) == identity
           for route in routes):
        # This rejects HEAD before reservation: accounting is not authorization.
        validate_destination(url, method="HEAD")


class SourceRequestPolicy:
    def __init__(self, proposal: dict, *, approval_reference: str,
                 conditional_authorized: bool, started_at: datetime, store,
                 candidates: list[dict] = ()):
        if not approval_reference or started_at.utcoffset() is None:
            raise PilotRequestError("APPROVAL_OR_START_MISSING")
        self.proposal = deepcopy(proposal)
        self.approval_reference = approval_reference
        self.conditional_authorized = conditional_authorized is True
        self.started_at = started_at
        self.store = store
        self.seeds = {s["url"]: s for s in self.proposal["exact_seed_requests"]}
        self.candidates = {c["url"]: deepcopy(c) for c in candidates}

    def register_candidate(self, candidate: dict, *, parent_reference: dict | None) -> None:
        """Carry a canonical navigation choice to reservation, granting nothing.

        authorize() still reconstructs its type and literal destination from
        the hash-bound parent inside the shared ledger transaction.
        """
        value = deepcopy(candidate)
        value["parent_reference"] = deepcopy(parent_reference)
        if not exact_public_url(value.get("url")):
            raise PilotRequestError("EXACT_DESTINATION_FORBIDDEN")
        self.candidates[value["url"]] = value

    def request_limits(self, url: str) -> tuple[int, int]:
        """Narrow native fetch defaults to the explicit grant, never expand it."""
        self.validate_destination(url)
        seed = self.seeds.get(url)
        rss = seed and "RSS" in seed.get("category", "")
        return (self.proposal["shared_limits"]["rss_timeout_seconds" if rss else "html_timeout_seconds"],
                seed["maximum_bytes"] if seed else self.proposal["conditional_html"]["maximum_bytes_each"])

    def validate_destination(self, url: str, method="GET") -> None:
        if (method != "GET" or not exact_public_url(url)
                or urlsplit(url).hostname not in self.proposal["exact_hosts"]
                or "#" in url or url not in self.seeds.keys() | self.candidates.keys()):
            raise PilotRequestError("EXACT_DESTINATION_FORBIDDEN")

    def check_window(self, now: datetime) -> None:
        if not 0 <= (now - self.started_at).total_seconds() < self.proposal["shared_limits"]["window_seconds"]:
            raise PilotRequestError("WINDOW_EXPIRED")

    def validate_request_parameters(self, url: str, timeout: int, maximum_bytes: int) -> None:
        self.validate_destination(url)
        seed = self.seeds.get(url)
        rss = seed and "RSS" in seed.get("category", "")
        limits = self.proposal["shared_limits"]
        timeout_cap = limits["rss_timeout_seconds" if rss else "html_timeout_seconds"]
        byte_cap = seed["maximum_bytes"] if seed else self.proposal["conditional_html"]["maximum_bytes_each"]
        if timeout > timeout_cap or maximum_bytes > byte_cap:
            raise PilotRequestError("REQUEST_RESOURCE_LIMIT")

    def authorize(self, url: str, method: str, entries: list[tuple], now: datetime) -> int:
        """Return byte cap only after every condition passes. No state mutation.

        Called in BEGIN IMMEDIATE, so request/byte/category/host quotas include
        concurrent and unfinished reservations. Unknown usage stays charged.
        """
        self.validate_destination(url, method)
        self.check_window(now)
        limits = self.proposal["shared_limits"]
        used_urls = [e[1] for e in entries]
        if url in used_urls:
            raise PilotRequestError("REPEATED_REQUEST_FORBIDDEN")
        if len(entries) >= limits["https_get_attempts"]:
            raise PilotRequestError("REQUEST_LIMIT")
        if sum(e[4] if e[4] is not None else e[3] for e in entries) >= limits["aggregate_bytes"]:
            raise PilotRequestError("BYTE_LIMIT")
        if url in self.seeds:
            # Exact seeds are explicitly approved discovery resources, not
            # automatic substantive evidence. Conditional rules cannot expand them.
            return self.seeds[url]["maximum_bytes"]
        if not self.conditional_authorized:
            raise PilotRequestError("CONDITIONAL_RULE_NOT_AUTHORIZED")
        candidate = self.candidates[url]
        parent = candidate.get("parent_url") or candidate.get("parent")
        seed = self.seeds.get(parent)
        if not seed or urlsplit(parent).hostname != urlsplit(url).hostname:
            raise PilotRequestError("CANDIDATE_PARENT_FORBIDDEN")
        receipt, body = self.store.verify_capture(candidate.get("parent_reference"))
        if (receipt["requested_url"] != parent or receipt["final_url"] != parent
                or receipt["status"] != 200 or receipt.get("redirects")
                or receipt["content_type"] not in {"text/html", "application/xhtml+xml"}
                or receipt["body_sha256"] != candidate.get("parent_sha256")):
            raise PilotRequestError("CANDIDATE_PROVENANCE_INVALID")
        # Reconstruct the exact link from original bytes. Caller-supplied page
        # types, labels, resource claims and locators cannot authorize requests.
        actual = next((c for c in publication_link_candidates(body, parent_url=parent) if c["url"] == url), None)
        if not actual:
            raise PilotRequestError("LITERAL_ANCHOR_MISSING")
        if candidate.get("anchor_locator") and candidate["anchor_locator"] != actual["anchor_locator"]:
            raise PilotRequestError("ANCHOR_LOCATOR_MISMATCH")
        if urlsplit(url).query:
            raise PilotRequestError("CONDITIONAL_QUERY_FORBIDDEN")
        if actual["resource_type"] != "HTML":
            raise PilotRequestError("RESOURCE_TYPE_UNRESOLVED_OR_FORBIDDEN")
        if actual["page_type"] != "SUBSTANTIVE_PUBLICATION":
            raise PilotRequestError("PAGE_TYPE_UNRESOLVED" if actual["page_type"] == "UNKNOWN_PAGE_TYPE" else "PAGE_TYPE_FORBIDDEN:" + actual["page_type"])
        if not candidate.get("anchor_locator"):
            raise PilotRequestError("ANCHOR_LOCATOR_MISSING")
        rule = self.proposal["conditional_html"]
        host = urlsplit(url).hostname
        group = next((g for g in ("official_or_local", "news") if host in rule[g + "_hosts"]), None)
        if group is None:
            raise PilotRequestError("CONDITIONAL_HOST_FORBIDDEN")
        conditional_urls = [u for u in used_urls if u not in self.seeds]
        if len(conditional_urls) >= limits["conditional_html"]:
            raise PilotRequestError("CONDITIONAL_LIMIT")
        if any(urlsplit(u).hostname == host for u in conditional_urls):
            raise PilotRequestError("CONDITIONAL_HOST_LIMIT")
        if sum(urlsplit(u).hostname in rule[group + "_hosts"] for u in conditional_urls) >= rule[group + "_maximum"]:
            raise PilotRequestError("CONDITIONAL_GROUP_LIMIT")
        return rule["maximum_bytes_each"]

    @property
    def maximum_total_bytes(self) -> int:
        return self.proposal["shared_limits"]["aggregate_bytes"]
