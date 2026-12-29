"""Extra pilot gate on top of the ordinary exact-page evidence checks."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import re
from urllib.parse import urlsplit

from dragon.claim_support import resolve_claim_support
from dragon.deep_research_executor import _classification, _same_institution_domain
from dragon.pilot_evidence import PilotEvidenceError, PilotEvidenceStore
from dragon.pilot_origin import OriginReviewError, verify_origin_review
from dragon.source_intelligence import normalize_url


def qualify_pilot_evidence(raw: dict, action: dict, store: PilotEvidenceStore, *,
                           review_directory=None, review_reference=None,
                           authorized_reviewers=frozenset()) -> dict:
    """Return a pilot gate decision, never overriding ordinary qualification.

    This is not a finality or publication decision. A successful origin review
    is a human assertion with inspectable citations, not proof of identity or a
    substitute for the existing exact-page and claim checks.
    """
    result = {"eligible": False, "state": "CAPSULE_UNVERIFIED", "origin_state": "UNRESOLVED"}
    candidate = deepcopy(raw)
    if candidate.get("verification_provenance") == "FIXTURE_VERIFIED_EXACT_PAGE":
        result["state"] = "SYNTHETIC_PREVALIDATION_FORBIDDEN"
        return result
    reference = candidate.get("pilot_capsule")
    try:
        metadata = store.verify_extraction(reference)
        receipt, _ = store.verify_capture(reference)
        text = candidate.get("text")
        if (not isinstance(text, str) or hashlib.sha256(text.encode("utf-8")).hexdigest() != metadata["extracted_text_sha256"]
                or candidate.get("content_hash") != metadata["extracted_text_sha256"]
                or candidate.get("response_body_sha256") != receipt["body_sha256"]
                or normalize_url(candidate.get("canonical_url") or "") != normalize_url(receipt["final_url"])):
            result["state"] = "CAPSULE_SOURCE_MISMATCH"
            return result
    except (PilotEvidenceError, OSError, UnicodeError, TypeError, ValueError):
        return result

    claim = action.get("requested_claim") or candidate.get("requested_claim") or {}
    if not isinstance(claim, dict) or not isinstance(claim.get("text"), str) or not claim["text"].strip():
        result["state"] = "REQUESTED_CLAIM_REQUIRED"
        return result
    candidate["requested_claim"] = deepcopy(claim)
    support = resolve_claim_support(candidate)
    if support.get("support_type") != "DIRECT_SUPPORT":
        result["state"] = "CLAIM_SUPPORT_UNRESOLVED"
        return result
    locator = dict(support.get("locator") or {})
    if "extracted_text_line" in locator:
        locator["line"] = locator.pop("extracted_text_line")
    try:
        store.verify_passage(reference, support.get("passage"), locator)
    except (PilotEvidenceError, OSError, UnicodeError, TypeError, ValueError):
        result["state"] = "CLAIM_PASSAGE_UNBOUND"
        return result
    result["claim_support"] = support
    _, _, validation = _classification(candidate, action, set(), evidence_store=store)
    result["native_validation"] = validation
    role = (validation or {}).get("source_role_resolution") or {}
    if validation and validation.get("state") == "VALIDATED_EVIDENCE" and role.get("evidence_role") == "PRIMARY":
        result.update(eligible=True, state="QUALIFIED", origin_state="FIRST_PARTY_ARTIFACT")
        return result
    text_lower = candidate["text"].casefold()
    if re.search(r"\bbased (?:entirely|exclusively|solely) on (?:a |the |an )?(?:official )?(?:press release|report|statement)\b", text_lower):
        result.update(state="DEPENDENT_ORIGIN", origin_state="CONFIRMED_INSTITUTIONAL_DEPENDENCE")
        return result
    if re.search(r"\b(?:according to|based on) (?:a |the |an )?(?:official )?(?:press release|official report|official statement)\b|selon un communiqué|d['’]après un communiqué|نقلا عن بلاغ|نقلاً عن بلاغ|حسب بلاغ", text_lower):
        result.update(state="DEPENDENCE_OR_ATTRIBUTION_REQUIRES_RESOLUTION", origin_state="INSTITUTIONAL_ATTRIBUTION")
        return result
    # A configured newsroom's identity can be established without accepting
    # its own statement about origin. A human may then review separate origin
    # evidence. Explicitly detected reuse remains ineligible.
    route = action.get("source_route") or {}
    publisher = (candidate.get("article_metadata") or {}).get("publisher") or {}
    attribution = candidate.get("article_attribution") or {}
    newsroom_identity = (isinstance(route, dict) and route.get("role") == "INDEPENDENT"
        and route.get("authority_class") == "INDEPENDENT_REPORTING"
        and route.get("independent_reporting_capable") is True and route.get("discovery_only") is False
        and _same_institution_domain(urlsplit(receipt["final_url"]).hostname or "", str(route.get("origin") or ""))
        and isinstance(publisher, dict) and bool(publisher.get("name"))
        and bool(attribution.get("author_byline")))
    native_independent = bool(validation and validation.get("state") == "VALIDATED_EVIDENCE" and role.get("evidence_role") == "INDEPENDENT")
    reviewable_unknown = bool(validation and validation.get("state") == "SOURCE_UNKNOWN"
        and role.get("reason") == "NEWS_ARTICLE_LINEAGE_OR_PUBLISHER_IDENTITY_INSUFFICIENT"
        and role.get("article_origin_state") in {"ORIGINAL_UNKNOWN", "SYNDICATION_UNRESOLVED"}
        and (validation.get("event_skeleton") or {}).get("state") == "CONCRETE_EVENT")
    if not newsroom_identity or not (native_independent or reviewable_unknown):
        result["state"] = "NATIVE_QUALIFICATION_NOT_PASSED"
        return result
    result["origin_state"] = "CLAIMED_INDEPENDENT_REPORTING"
    if review_directory is None or review_reference is None:
        result["state"] = "INDEPENDENT_ORIGIN_REVIEW_REQUIRED"
        return result
    try:
        review = verify_origin_review(review_directory, review_reference, store, set(authorized_reviewers))
        if review["subject"]["reference"] != reference or review["claim"] != claim["text"]:
            raise OriginReviewError("REVIEW_SUBJECT_MISMATCH")
    except (OriginReviewError, OSError, KeyError, TypeError, ValueError):
        result["state"] = "INDEPENDENT_ORIGIN_REVIEW_INVALID"
        return result
    if reviewable_unknown:
        # Pilot review cannot rewrite the role resolved by the native path.
        result.update(state="NATIVE_QUALIFICATION_NOT_PASSED",
                      origin_state="HUMAN_REVIEWED_ORIGIN_NATIVE_ROLE_UNRESOLVED",
                      origin_review_reference=deepcopy(review_reference))
        return result
    result.update(eligible=True, state="QUALIFIED", origin_state="HUMAN_REVIEWED_INDEPENDENT_ORIGIN",
                  origin_review_reference=deepcopy(review_reference))
    return result
