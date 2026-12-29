"""Fail-closed geographic compatibility for contextual hard-lane queries.

This module only gates query context. Scope metadata never grants evidence or
changes source-role, temporal, or publication decisions.
"""

from __future__ import annotations

from urllib.parse import urlsplit


COUNTRY_ALIASES = {
    "morocco": "MA", "ma": "MA", "maroc": "MA", "المغرب": "MA",
    "kenya": "KE", "ke": "KE", "kenya republic": "KE",
    "united kingdom": "GB", "great britain": "GB", "britain": "GB",
    "uk": "GB", "gb": "GB", "england": "GB",
    "united states": "US", "us": "US", "usa": "US",
    "france": "FR", "fr": "FR", "germany": "DE", "de": "DE",
    "uganda": "UG", "ug": "UG", "democratic republic of the congo": "CD",
    "congo-kinshasa": "CD", "cd": "CD",
}

_STRUCTURED_SCOPE_FIELDS = (
    "geography", "event_geography", "geographic_scope", "countries", "country",
    "jurisdiction", "event_location", "location", "source_region", "region",
    "target_scope", "source_scope",
)


def _items(value: object) -> list[object]:
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value] if value is not None else []


def _resolve_values(values: list[object]) -> list[str] | None:
    if not values:
        return None
    codes = [_country_code(value) for value in values]
    # Multiple countries need an explicit cross-border relationship.  This
    # query gate has no such contract, so it fails closed on ambiguous scope.
    if any(code is None for code in codes) or len(set(codes)) != 1:
        return None
    return sorted(set(codes))


def _country_code(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.casefold().replace("_", " ").split()).strip(" ,;/")
    if normalized in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[normalized]
    # Structured scopes such as "Morocco/national" retain an explicit country
    # token; arbitrary titles and prose are never passed to this resolver.
    for alias, code in sorted(COUNTRY_ALIASES.items(), key=lambda pair: len(pair[0]), reverse=True):
        if len(alias) > 2 and (f"/{alias}" in f"/{normalized}" or f" {alias}" in f" {normalized}"):
            return code
    return None


def candidate_scope(candidate: dict, packet: dict, matched_source_ids: list[str] | None = None) -> dict:
    """Resolve only declared candidate fields, then linked primary-source hosts."""
    for container_name in ("event_scope", "event_metadata", "event"):
        container = candidate.get(container_name)
        if isinstance(container, dict):
            for field in _STRUCTURED_SCOPE_FIELDS:
                if field in container:
                    values = _items(container[field])
                    countries = _resolve_values(values) or []
                    return {"status": "RESOLVED" if countries else "UNRESOLVED", "countries": countries,
                            "source": f"candidate.{container_name}.{field}"}
    for field in _STRUCTURED_SCOPE_FIELDS:
        if field in candidate:
            values = _items(candidate[field])
            countries = _resolve_values(values) or []
            return {"status": "RESOLVED" if countries else "UNRESOLVED", "countries": countries,
                    "source": f"candidate.{field}"}

    # The preserved packet has no explicit country field. For this fallback,
    # require the candidate's exact PRIMARY evidence linkage and a country-code
    # host in that linked source record. Titles/facts are deliberately ignored.
    source_ids = set(str(item) for item in (candidate.get("primary_evidence_source_ids") or []))
    source_ids.update(str(item) for item in (matched_source_ids or []))
    records = {
        str(item.get("id")): item for item in packet.get("sources", [])
        if isinstance(item, dict) and item.get("id")
    }
    countries = set()
    source_hosts = []
    for source_id in sorted(source_ids):
        record = records.get(source_id)
        if not record or str(record.get("source_type") or "").casefold() not in {"primary", "official"}:
            continue
        host = (urlsplit(str(record.get("url") or "")).hostname or "").casefold().rstrip(".")
        source_hosts.append(host)
        labels = host.split(".")
        if len(labels) >= 2:
            suffix = labels[-1]
            code = {"uk": "GB", "ke": "KE", "ma": "MA", "us": "US", "fr": "FR", "de": "DE", "ug": "UG", "cd": "CD"}.get(suffix)
            if code:
                countries.add(code)
    resolved_countries = sorted(countries) if len(countries) == 1 else []
    return {"status": "RESOLVED" if resolved_countries else "UNRESOLVED", "countries": resolved_countries,
            "source": "linked_primary_source_country_host" if resolved_countries else ("AMBIGUOUS_LINKED_PRIMARY_COUNTRY_SCOPE" if countries else "NO_STRUCTURED_GEOGRAPHY"),
            "source_hosts": source_hosts}


def _scope_from_route(route: dict | None) -> dict:
    if not isinstance(route, dict):
        return {"status": "UNRESOLVED", "countries": [], "source": "NO_CONFIGURED_ROUTE_SCOPE"}
    for field in (
        "geography", "country", "jurisdiction", "source_region", "authority_scope",
        "target_scope", "source_scope",
    ):
        if field not in route:
            continue
        values = _items(route[field])
        text = " ".join(str(value) for value in values).casefold()
        if any(token in text for token in ("global", "international", "worldwide")):
            return {"status": "GLOBAL", "countries": [], "source": f"route.{field}"}
        countries = _resolve_values(values) or []
        if countries:
            return {"status": "RESOLVED", "countries": countries, "source": f"route.{field}"}
        if any(str(value).strip().casefold() not in {"", "unspecified", "unknown", "none"} for value in values):
            return {"status": "UNRESOLVED", "countries": [], "source": f"route.{field}"}
    return {"status": "UNRESOLVED", "countries": [], "source": "NO_CONFIGURED_ROUTE_SCOPE"}


def strategy_scope(route: dict | None, *, route_scoped: bool, geography: object = None) -> dict:
    """Collect every explicit scope constraining a concrete query strategy."""
    constraints = []
    if route_scoped:
        constraints.append(_scope_from_route(route))
    if geography:
        countries = _resolve_values(_items(geography)) or []
        constraints.append({"status": "RESOLVED" if countries else "UNRESOLVED", "countries": countries,
                            "source": "strategy.query_geography"})
    status = "RESOLVED" if constraints and all(item["status"] in {"RESOLVED", "GLOBAL"} for item in constraints) else "UNRESOLVED"
    return {"status": status, "constraints": constraints,
            "route_id": route.get("route_id") if isinstance(route, dict) else None,
            "source_family": route.get("source_family") if isinstance(route, dict) else None}


def compare_candidate_to_strategy(candidate: object, strategy: object) -> tuple[str, str]:
    """Return COMPATIBLE/MISMATCH/UNRESOLVED and a stable explanation."""
    if not isinstance(candidate, dict) or candidate.get("status") != "RESOLVED":
        return "UNRESOLVED", "CONTEXT_SCOPE_UNRESOLVED"
    candidate_countries = set(candidate.get("countries") or [])
    if not candidate_countries or not isinstance(strategy, dict):
        return "UNRESOLVED", "CONTEXT_SCOPE_UNRESOLVED"
    constraints = strategy.get("constraints")
    if not isinstance(constraints, list) or not constraints:
        return "UNRESOLVED", "CONTEXT_SCOPE_UNRESOLVED"
    for constraint in constraints:
        if not isinstance(constraint, dict):
            return "UNRESOLVED", "CONTEXT_SCOPE_UNRESOLVED"
        if constraint.get("status") == "GLOBAL":
            continue
        if constraint.get("status") != "RESOLVED":
            return "UNRESOLVED", "CONTEXT_SCOPE_UNRESOLVED"
        if not candidate_countries.intersection(constraint.get("countries") or []):
            return "MISMATCH", "CONTEXT_SCOPE_MISMATCH"
    return "COMPATIBLE", "CONTEXT_SCOPE_COMPATIBLE"
