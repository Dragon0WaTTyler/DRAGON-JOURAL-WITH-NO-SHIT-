"""Deterministic institutional page typing and bounded listing navigation."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from dragon.source_intelligence import normalize_url
from dragon.discovery import normalize_source_metadata


PAGE_TYPES = {
    "ARTICLE_DETAIL", "OFFICIAL_NOTICE", "OFFICIAL_DECISION", "PRESS_RELEASE",
    "REPORT_DETAIL", "PROCUREMENT_NOTICE", "SERVICE_NOTICE", "LISTING_PAGE",
    "SEARCH_RESULTS_PAGE", "CATEGORY_PAGE", "PORTAL_HOME", "AGGREGATOR",
    "UNKNOWN_PAGE_TYPE", "NEWS_INDEX", "PRESS_RELEASE_INDEX", "DOCUMENT_INDEX",
    "REPORT_INDEX", "PUBLICATION_INDEX", "PROCUREMENT_LISTING", "SEARCH_RESULTS_PAGE",
    "CATEGORY_PAGE", "ARCHIVE_INDEX", "DATASET_INDEX", "OTHER_NAVIGATION",
}

NAVIGATION_PAGE_TYPES = {
    "LISTING_PAGE", "NEWS_INDEX", "PRESS_RELEASE_INDEX", "DOCUMENT_INDEX",
    "REPORT_INDEX", "PUBLICATION_INDEX", "PROCUREMENT_LISTING", "SEARCH_RESULTS_PAGE",
    "CATEGORY_PAGE", "ARCHIVE_INDEX", "DATASET_INDEX", "OTHER_NAVIGATION", "PORTAL_HOME",
}

OUTBOUND_LINK_TYPES = {
    "CITED_PRIMARY_SOURCE", "OFFICIAL_SERVICE_DESTINATION", "OFFICIAL_DOCUMENT",
    "INSTITUTIONAL_DETAIL", "BACKGROUND_REFERENCE", "NEWSROOM_SOURCE",
    "AGGREGATOR_LINK", "SOCIAL_LINK", "UNRELATED_LINK", "LINK_RELATION_UNRESOLVED",
}

_AGGREGATOR_HOSTS = {"news.google.com", "www.google.com"}
_SOCIAL_HOSTS = {"facebook.com", "www.facebook.com", "x.com", "twitter.com", "www.twitter.com", "instagram.com", "www.instagram.com", "youtube.com", "www.youtube.com", "tiktok.com", "www.tiktok.com"}
_INSTITUTION_MARKERS = (
    "ministry", "department", "authority", "agency", "commission", "office",
    "government", "public", "institution", "university", "municipality",
    "وزارة", "مؤسسة", "هيئة", "مصلحة", "جامعة", "جماعة", "حكومي",
)
_SERVICE_MARKERS = (
    "registration", "deadline", "eligibility", "application", "procedure", "service",
    "schedule", "notice", "inscription", "candidature", "date limite", "procédure", "service public",
    "تسجيل", "التسجيل", "الترشح", "منصة", "مباراة", "آخر أجل", "أجل", "ولوج", "مسطرة", "خدمة", "إعلان",
)
_ACCOUNTABILITY_MARKERS = (
    "audit", "inspection", "oversight", "enforcement", "regulator", "court", "prosecution",
    "finding", "decision", "procurement", "tender", "contrat", "contrôle", "cour des comptes",
    "افتحاص", "رقابة", "تفتيش", "محكمة", "نيابة", "صفقة", "قرار", "مراقبة",
)
_NAVIGATION_NOISE = {
    "home", "homepage", "about", "contact", "login", "privacy", "terms", "cookies",
    "accueil", "connexion", "اتصل", "الرئيسية", "من نحن",
}
_EXPLICIT_ANNOUNCEMENT_MARKERS = (
    "press release", "press-release", "official announcement", "public notice",
    "communiqué", "communique", "بلاغ صحفي", "بلاغ رسمي", "إعلان رسمي",
)

_OFFICIAL_HOST_MARKERS = (".gov", ".gov.", ".ac.", ".ma")
_CITATION_MARKERS = ("according to", "announced by", "in a circular", "in a decision", "official portal", "selon le ministère", "selon l'autorité", "وفق", "حسب", "بلاغ", "قرار", "منصة رسمية")
_DOCUMENT_MARKERS = (".pdf", "circular", "decision", "notice", "report", "directive", "communique", "بلاغ", "قرار", "تقرير", "مذكرة")

_ARTIFACT_MARKERS = {
    "AUDIT_REPORT": ("audit report", "audit", "report", "rapport", "rapport annuel", "findings", "publication", "pdf", "تقرير", "افتحاص", "نتائج المراقبة"),
    "CONTRACT_AWARD": ("award", "attribution", "contract", "marché", "résultat", "supplier", "fournisseur", "نتيجة", "إسناد", "صفقة"),
    "SERVICE_NOTICE": ("notice", "announcement", "service", "procedure", "schedule", "deadline", "registration", "communiqué", "avis", "إشعار", "إعلان", "خدمة", "مسطرة", "آخر أجل", "منصة"),
    "STATISTICAL_RELEASE": ("bulletin", "dataset", "release", "indicator", "table", "statistics", "publication", "بيانات", "إحصائيات", "مؤشر", "نشرة"),
    "PRESS_RELEASE": ("press release", "communiqué", "communique", "بلاغ صحفي", "بلاغ"),
    "DIRECTIVE": ("directive", "circular", "دورية", "تعليمة", "توجيه"),
    "DECISION": ("decision", "décision", "قرار"),
    "PARLIAMENTARY_RECORD": ("parliament", "committee", "question", "parlement", "لجنة", "سؤال برلماني"),
}

_ARTIFACT_PATH_MARKERS = {
    "AUDIT_REPORT": ("report", "rapport", "audit", "publication", "avis", "communique", "pdf", "document"),
    "CONTRACT_AWARD": ("attribution", "result", "résultat", "award", "contract", "marché", "pv"),
    "SERVICE_NOTICE": ("notice", "avis", "service", "procedure", "inscription", "registration", "annonce", "communique"),
    "STATISTICAL_RELEASE": ("bulletin", "dataset", "release", "publication", "download", "table"),
}

# This is intentionally a small identity hint, not an evidence whitelist.
# Maroc.ma is already a verified source-map profile; the hint lets provenance
# code identify its portal publisher without treating every page as original
# institutional evidence.
_VERIFIED_OFFICIAL_PORTAL_DOMAINS = {"maroc.ma", "www.maroc.ma"}


def classify_outbound_link(parent_url: str, link_url: str, *, label: str = "", context: str = "", semantic_target: str | None = None, institution_domain: str | None = None) -> dict:
    """Classify a discovered link for bounded navigation, never as evidence."""
    parent = normalize_url(str(parent_url or ""))
    link = normalize_url(str(link_url or ""))
    p_host = (urlsplit(parent).hostname or "").casefold()
    host = (urlsplit(link).hostname or "").casefold()
    path = (urlsplit(link).path or "/").casefold()
    target = str(semantic_target or "").upper()
    # Classify the destination from link-local signals.  Parent-page prose is
    # discovery context, not a property of every anchor; including it here
    # would turn language switches and navigation links into fake citations.
    haystack = f"{label} {link}".casefold()
    same_domain = bool(host and p_host and (host == p_host or host.endswith("." + p_host) or p_host.endswith("." + host)))
    official_domain = bool(host and (host.endswith(".gov.ma") or host.endswith(".gov") or host.endswith(".ac.ma") or (institution_domain and host == str(institution_domain).casefold())))
    service = any(marker in haystack for marker in _SERVICE_MARKERS) or any(token in path for token in ("application", "inscription", "candidature", "register", "service", "portal", "suivi"))
    document = any(marker in haystack for marker in _DOCUMENT_MARKERS)
    citation = any(marker in haystack for marker in _CITATION_MARKERS)
    if not link or urlsplit(link).scheme != "https":
        kind = "LINK_RELATION_UNRESOLVED"
        reason = "UNSUPPORTED_OR_NONPUBLIC_SCHEME"
    elif host in _AGGREGATOR_HOSTS or "news.google.com/rss" in link:
        kind, reason = "AGGREGATOR_LINK", "AGGREGATOR_HOST"
    elif host in _SOCIAL_HOSTS:
        kind, reason = "SOCIAL_LINK", "SOCIAL_HOST"
    elif path in {"", "/"} and official_domain:
        kind, reason = "INSTITUTIONAL_DETAIL", "OFFICIAL_HOMEPAGE_NAVIGATION_ONLY"
    elif official_domain and service and target == "SERVICE":
        kind, reason = "OFFICIAL_SERVICE_DESTINATION", "OFFICIAL_SERVICE_ROUTE"
    elif official_domain and (document or citation):
        kind, reason = "CITED_PRIMARY_SOURCE" if citation else "OFFICIAL_DOCUMENT", "OFFICIAL_ARTIFACT_SIGNAL"
    elif official_domain and (same_domain or institution_domain):
        kind, reason = "INSTITUTIONAL_DETAIL", "OFFICIAL_INSTITUTION_RELATION"
    elif same_domain and document:
        kind, reason = "INSTITUTIONAL_DETAIL", "SAME_DOMAIN_DOCUMENT_ROUTE"
    elif any(marker in haystack for marker in ("news", "article", "press", "صحافة", "خبر")):
        kind, reason = "NEWSROOM_SOURCE", "NEWSROOM_SIGNAL"
    elif any(marker in haystack for marker in ("facebook.com", "twitter.com", "instagram.com", "youtube.com")):
        kind, reason = "SOCIAL_LINK", "SOCIAL_SIGNAL"
    elif same_domain:
        kind, reason = "BACKGROUND_REFERENCE", "SAME_DOMAIN_NON_ARTIFACT"
    else:
        kind, reason = "UNRELATED_LINK", "NO_INSTITUTION_OR_SEMANTIC_RELATION"
    return {"url": link, "label": str(label or ""), "type": kind, "reason": reason,
            "same_domain": same_domain, "cross_domain": bool(host and p_host and not same_domain),
            "official_looking": official_domain, "service_signal": service, "document_signal": document,
            "citation_signal": citation}


def extract_outbound_link_candidates(raw: dict, *, semantic_target: str | None = None, institution_domain: str | None = None) -> list[dict]:
    """Extract links from structured fields and Markdown text with provenance."""
    parent = str(raw.get("canonical_url") or raw.get("url") or "")
    context = " ".join(str(raw.get(key) or "") for key in ("title", "text", "extracted_text"))
    items = _link_items(raw)
    result = []
    for url, label in items:
        result.append(classify_outbound_link(parent, url, label=label, context=context, semantic_target=semantic_target, institution_domain=institution_domain))
    return result


def extract_actor_attributions(raw: dict) -> dict:
    """Extract concrete institutional actors and attribution phrases as routing metadata."""
    text = " ".join(str(raw.get(key) or "") for key in ("title", "text", "extracted_text", "claim"))
    phrases = [text[m.start():m.end()].strip() for m in re.finditer(r"(?:according to|announced by|in a circular|in a decision|وفق(?:ا لـ)?|حسب|بلاغ|قرار|بناء على)[^.;\n]{0,140}", text, flags=re.I)]
    known = (
        ("Supreme Audit Council", ("Supreme Audit Council", "Cour des comptes", "المجلس الأعلى للحسابات")),
        ("General Inspectorate of Finance", ("General Inspectorate of Finance", "Inspection Générale des Finances", "المفتشية العامة للمالية")),
        ("General Directorate of National Security", ("DGSN", "Direction Générale de la Sûreté Nationale", "المديرية العامة للأمن الوطني")),
        ("Public Prosecution", ("Public Prosecution", "Parquet", "النيابة العامة")),
    )
    actors = []
    lowered = text.casefold()
    for canonical, aliases in known:
        matched = [alias for alias in aliases if alias.casefold() in lowered]
        if matched:
            actors.append({"name": canonical, "aliases": matched, "confidence": "HIGH", "provenance": "TEXT_OR_TITLE"})
    identifiers = sorted(set(re.findall(r"\b(?:[A-Z]{2,}[\-/]?\d{2,}|\d{3,})\b", text)))
    return {"actors": actors, "attribution_phrases": phrases[:8], "document_identifiers": identifiers[:8]}


def extract_document_references(raw: dict) -> list[dict]:
    """Extract observed document/issuer references without assigning a role."""
    text = " ".join(str(raw.get(key) or "") for key in ("title", "text", "extracted_text", "claim"))
    refs: list[dict] = []
    patterns = (
        ("CIRCULAR", r"(?:دورية|circular)", ("Public Prosecution", ("النيابة العامة", "رئاسة النيابة العامة", "public prosecution", "parquet"))),
        ("COMMUNIQUE", r"(?:بلاغ|communiqué|communique)", ("Ministry of Interior", ("وزارة الداخلية", "وزير الداخلية", "ministry of interior"))),
        ("DIRECTIVE", r"(?:توجيهات|تعليمة|directive|enforcement instruction)", (None, ())),
        ("DECISION", r"(?:قرار|decision)", (None, ())),
        ("SERVICE_NOTICE", r"(?:إشعار|منصة|آخر أجل|service notice|deadline|procedure)", (None, ())),
    )
    for kind, pattern, issuer_spec in patterns:
        match = re.search(pattern, text, flags=re.I)
        if not match:
            continue
        issuer, aliases = issuer_spec
        local_text = text[max(0, match.start() - 180): match.end() + 220]
        if issuer and not any(alias.casefold() in local_text.casefold() for alias in aliases):
            issuer, aliases = None, ()
        if issuer is None:
            for candidate, candidate_aliases in (
                ("Public Prosecution", ("النيابة العامة", "رئاسة النيابة العامة", "public prosecution", "parquet")),
                ("Ministry of Interior", ("وزارة الداخلية", "وزير الداخلية", "ministry of interior")),
                ("Supreme Audit Council", ("المجلس الأعلى للحسابات", "supreme audit council", "cour des comptes")),
            ):
                # An institution mentioned elsewhere on a page is not the
                # issuer of this document; require proximity to the matched
                # document phrase.
                if any(alias.casefold() in local_text.casefold() for alias in candidate_aliases):
                    issuer = candidate
                    aliases = candidate_aliases
                    break
        refs.append({
            "document_type": kind,
            "issuer": issuer,
            "identifier": None,
            "matched_text": text[max(0, match.start() - 90): match.end() + 140].strip(),
            "provenance": "PAGE_TEXT_EXPLICIT",
            "issuer_provenance": "PAGE_TEXT_EXPLICIT" if issuer else "ISSUER_UNRESOLVED",
        })
    # Keep explicit identifiers, but never mistake a bare year for one.
    for ref in refs:
        # Numbers elsewhere on the page may identify a law, company or
        # registry entry rather than this document. Require a nearby locator.
        explicit_ids = sorted(set(re.findall(r"\b(?:[A-Z]{2,}[\-/]?\d{2,}|(?:رقم|no\.?)\s+[A-Za-z0-9\-/]+|n°\s*[A-Za-z0-9\-/]+)\b", ref["matched_text"], flags=re.I)))
        if explicit_ids:
            ref["identifier"] = explicit_ids[0]
    return refs[:8]


def detect_official_portal_republication(raw: dict) -> dict:
    """Record an official portal's stated origin without collapsing provenance."""
    url = str(raw.get("canonical_url") or raw.get("url") or "")
    host = (urlsplit(url).hostname or "").casefold()
    metadata = raw.get("article_metadata") if isinstance(raw.get("article_metadata"), dict) else {}
    publisher = metadata.get("publisher") if isinstance(metadata.get("publisher"), dict) else {}
    text = " ".join(str(raw.get(key) or "") for key in ("title", "text", "extracted_text", "claim"))
    route = raw.get("source_route") if isinstance(raw.get("source_route"), dict) else {}
    profile = raw.get("publisher_profile") if isinstance(raw.get("publisher_profile"), dict) else {}
    issuer = raw.get("issuing_institution") or raw.get("stated_issuing_institution") or metadata.get("issuing_institution")
    issuer_identity_reason = "PAGE_STRUCTURED_ISSUER" if issuer else None
    references = extract_document_references(raw)
    if not issuer:
        reference = next((item for item in references if item.get("issuer")), None)
        issuer = reference.get("issuer") if reference else None
        issuer_identity_reason = "PAGE_TEXT_DOCUMENT_ISSUER" if issuer else None
    if not issuer:
        # An attribution preposition alone is not identity evidence: it also
        # appears in ordinary prose such as "selon les critères" and
        # "according to the same criteria".  It can confirm only an already
        # identifiable page-observed institution, never turn the following
        # source-text fragment into an issuer.
        match = re.search(r"(?:according to|announced by|selon|وفق(?:ا لـ)?|حسب)\s+([^.;\n]{3,120})", text, flags=re.I)
        if match:
            attributed_text = match.group(1).strip()
            for actor in extract_actor_attributions(raw).get("actors", []):
                aliases = (actor.get("name"), *(actor.get("aliases") or [])) if isinstance(actor, dict) else ()
                if any(str(alias or "").casefold() in attributed_text.casefold() for alias in aliases):
                    issuer = str(actor.get("name") or "").strip()
                    issuer_identity_reason = "PAGE_TEXT_IDENTIFIABLE_ATTRIBUTION"
                    break
            if not issuer:
                issuer_identity_reason = "ATTRIBUTION_TEXT_NOT_IDENTIFIABLE"
    route_provenance = str(route.get("verification_provenance") or "").casefold()
    canonical_profile_domain = str(profile.get("canonical_domain") or "").casefold().strip(".")
    official_portal = (
        host.endswith(".gov.ma") or host.endswith(".gov")
        or host in _VERIFIED_OFFICIAL_PORTAL_DOMAINS
        or canonical_profile_domain in _VERIFIED_OFFICIAL_PORTAL_DOMAINS
        or "official-national-portal" in route_provenance
    )
    publisher_name = publisher.get("name") or raw.get("publisher") or host
    wire_credit = bool(re.search(r"(?:\(\s*ومع\s*:|\bMAP\b|Maghreb\s+Arabe\s+Presse)", text, flags=re.I))
    content_origin = "MAP" if wire_credit else None
    publisher_folded = str(publisher_name or "").casefold().strip()
    issuer_folded = str(issuer or "").casefold().strip()
    republished = official_portal and bool(content_origin or (issuer and issuer_folded != publisher_folded))
    return {
        "portal_identity_state": "OFFICIAL_NATIONAL_PORTAL" if official_portal else "PORTAL_IDENTITY_UNRESOLVED",
        "article_origin_state": "OFFICIAL_PORTAL_REPUBLICATION" if republished else "ORIGIN_UNRESOLVED",
        "portal_publisher": publisher_name if official_portal else None,
        "portal_owner": publisher_name if official_portal else None,
        "content_origin": content_origin,
        "issuing_institution": str(issuer).strip() if issuer else None,
        "issuer_identity_state": "IDENTIFIABLE" if issuer else "UNRESOLVED",
        "issuer_identity_reason": issuer_identity_reason or "ISSUER_NOT_OBSERVED",
        "document_references": references,
        "original_artifact_state": "ORIGINAL_ARTIFACT_NOT_FOUND" if republished else "ORIGINAL_ARTIFACT_NOT_REQUIRED_FOR_NARROW_CLAIM" if official_portal else "ORIGINAL_ARTIFACT_NOT_FOUND",
        "origin_relationship": "PORTAL_REPUBLISHES_ISSUER" if republished else "PORTAL_ORIGIN_UNRESOLVED" if official_portal else "UNRESOLVED",
        "provenance_edges": ([
            {"type": "PUBLISHED_BY", "from": "artifact", "to": publisher_name},
            *([{ "type": "CONTENT_ORIGINATED_BY", "from": "artifact", "to": content_origin}] if content_origin else []),
            *([{ "type": "DOCUMENT_ISSUED_BY", "from": "artifact", "to": str(issuer).strip()}] if issuer else []),
        ] if official_portal else []),
    }


def _text(raw: dict) -> str:
    metadata = raw.get("article_metadata") if isinstance(raw.get("article_metadata"), dict) else {}
    signals = metadata.get("signals") if isinstance(metadata.get("signals"), dict) else {}
    return " ".join(str(raw.get(key) or "") for key in ("title", "text", "extracted_text", "publisher")) + " " + " ".join(str(value or "") for value in signals.values())


def _has_substantive_article_identity(raw: dict) -> bool:
    """Require a substantial extracted body and matching visible article identity.

    Structured article metadata is corroborative only: its headline must agree
    with the page H1, and the extracted text must contain multiple prose-sized
    paragraphs. This lets an exact child fetch escape a discovery-task label
    without allowing schema markup alone to turn a listing into an article.
    """
    metadata = raw.get("article_metadata") if isinstance(raw.get("article_metadata"), dict) else {}
    signals = metadata.get("signals") if isinstance(metadata.get("signals"), dict) else {}
    headline = str(signals.get("jsonld_headline") or metadata.get("title") or raw.get("title") or "")
    visible_heading = str(signals.get("h1") or "")
    if not headline.strip() or not visible_heading.strip():
        return False

    def identity(value: str) -> str:
        return re.sub(r"[^\w\u0600-\u06ff]+", "", value.casefold(), flags=re.UNICODE)

    identities = [headline, visible_heading]
    for candidate in (metadata.get("title"), raw.get("title")):
        if str(candidate or "").strip():
            identities.append(str(candidate))
    if len({identity(value) for value in identities}) != 1:
        return False
    text = str(raw.get("text") or raw.get("extracted_text") or "").strip()
    paragraphs = [part.strip() for part in re.split(r"\n+|\r+", text) if len(part.strip()) >= 60]
    return len(text) >= 500 and len(paragraphs) >= 3


def classify_page_type(raw: dict, *, action: dict | None = None) -> str:
    """Classify material shape without assigning an evidence role."""
    raw = normalize_source_metadata(raw)
    action = action or {}
    host = (urlsplit(str(raw.get("canonical_url") or raw.get("url") or "")).hostname or "").casefold()
    path = (urlsplit(str(raw.get("canonical_url") or raw.get("url") or "")).path or "/").casefold()
    metadata = raw.get("article_metadata") if isinstance(raw.get("article_metadata"), dict) else {}
    types = {str(value).casefold() for value in metadata.get("jsonld_article_types", [])}
    content_type = str(raw.get("content_type") or "").casefold()
    text = _text(raw).casefold()
    title = str(raw.get("title") or "").casefold()
    if host in _AGGREGATOR_HOSTS or "news.google.com/rss" in str(raw.get("url") or "").casefold():
        return "AGGREGATOR"
    if "sitemap" in path.rsplit("/", 1)[-1]:
        return "OTHER_NAVIGATION"
    if raw.get("material_type") or content_type == "application/pdf":
        # An explicit document heading identifies its shape, not its issuer or evidentiary role.
        if (content_type == "application/pdf" or str(raw.get("material_type") or "").upper() == "PDF") and str(raw.get("text") or raw.get("extracted_text") or "").lstrip().casefold().startswith(("communiqué du ", "communique du ")):
            return "PRESS_RELEASE"
        if any(marker in text for marker in _ACCOUNTABILITY_MARKERS + ("report", "rapport", "تقرير")):
            return "REPORT_DETAIL"
        return "UNKNOWN_PAGE_TYPE"
    explicit_announcement = any(marker in text for marker in _EXPLICIT_ANNOUNCEMENT_MARKERS)
    if (action.get("discovery_only") and raw.get("links") and not _has_substantive_article_identity(raw)
            and not explicit_announcement):
        return "LISTING_PAGE"
    if any(marker in title or marker in text[:1800] for marker in ("search results", "résultats de recherche", "نتائج البحث")):
        return "SEARCH_RESULTS_PAGE"
    # Public procurement portals expose search forms/results under route names
    # that also contain ``notice``/``award`` tokens.  Treat those surfaces as
    # navigation, not as exact procurement artifacts; the row/detail result
    # must be fetched before evidence classification can begin.
    if any(marker in path for marker in ("entrepriseadvancedsearch", "advancedsearch", "searchresults", "resultats-recherche")):
        return "SEARCH_RESULTS_PAGE"
    if any(marker in path for marker in ("/category/", "/categories/", "/tag/", "/archive/", "/rubrique/")):
        return "CATEGORY_PAGE"
    if int(action.get("navigation_depth", 0) or 0) > 0 and not action.get("discovery_only") and raw.get("title") and (raw.get("text") or raw.get("extracted_text")) and len(raw.get("links") or []) < 10:
        return "ARTICLE_DETAIL"
    # Known public navigation surfaces are not article evidence, even when a
    # discovery adapter supplies a synthetic timestamp for the route.
    section_markers = ("/digital-services", "/services-numeriques", "/actualites", "/news", "/publications", "/downloads", "/press-releases", "/communique", "/rapports", "/reports")
    section_root = next((marker for marker in section_markers if path.rstrip("/") == marker), None)
    is_section_index = section_root is not None or any(
        path.startswith(marker + "/page/") for marker in section_markers
    )
    if is_section_index:
        marker = section_root or next(marker for marker in section_markers if path.startswith(marker + "/page/"))
        if any(marker in path for marker in ("/digital-services", "/services-numeriques")):
            return "CATEGORY_PAGE"
        if marker in ("/publications", "/downloads", "/rapports", "/reports"):
            return "REPORT_INDEX" if marker in ("/rapports", "/reports") else "PUBLICATION_INDEX"
        if marker in ("/press-releases", "/communique"):
            return "PRESS_RELEASE_INDEX" if not raw.get("published_at") else "PRESS_RELEASE"
        if marker in ("/actualites", "/news") and not raw.get("published_at"):
            return "NEWS_INDEX"
    # About/contact/legal/department landing pages are navigation material even
    # when an extractor supplies a synthetic publication date.  They may be
    # useful for ownership discovery, never as exact event artifacts.
    normalized_path = path.rstrip("/") or "/"
    if any(normalized_path == marker or normalized_path.endswith(marker) for marker in ("/about", "/about-us", "/contact", "/who-we-are", "/communication")):
        return "NAVIGATION_PAGE"
    strong_event = ("deadline", "date limite", "آخر أجل", "registration closes", "enforcement decision", "قرار تنفيذي", "audit finding", "نتيجة الافتحاص")
    # Localised portal roots are navigation/ownership material even when an
    # extractor exposes a page-level timestamp.  Only an explicit event-like
    # body can make such a root an artifact candidate.
    if path.rstrip("/") in {"", "/", "/ar", "/fr", "/en"} and not any(marker in text for marker in strong_event):
        return "PORTAL_HOME"
    if path in {"", "/", "/index.html", "/index.php"} and not raw.get("published_at") and not raw.get("links") and ("portal" in text or "homepage" in title or not any(marker in text for marker in _SERVICE_MARKERS + _ACCOUNTABILITY_MARKERS)) and not any(marker in text for marker in strong_event):
        return "PORTAL_HOME"
    if any(marker in text for marker in ("official decision", "enforcement decision", "قرار رسمي", "قرار إداري")):
        return "OFFICIAL_DECISION"
    if any(marker in text for marker in ("press release", "press-release", "communiqué", "بلاغ صحفي")):
        return "PRESS_RELEASE"
    if any(marker in text for marker in ("procurement notice", "tender notice", "appel d'offres", "صفقة عمومية", "طلب عروض")):
        return "PROCUREMENT_NOTICE"
    if any(marker in text for marker in _SERVICE_MARKERS) and any(marker in text for marker in ("deadline", "date limite", "آخر أجل", "registration", "تسجيل", "notice", "إعلان")):
        return "SERVICE_NOTICE"
    if any(marker in text for marker in ("audit report", "inspection report", "rapport d'audit", "rapport", "situation du marché", "présentent", "table marocaine", "تقرير الافتحاص")):
        return "REPORT_DETAIL"
    # Apply the task-level discovery label only after exact page structure has
    # been checked for identifiable notices and articles. A child fetch may
    # inherit discovery_only from its parent route.
    if action.get("discovery_only") and not _has_substantive_article_identity(raw) and (raw.get("links") or len(text) > 0):
        return "LISTING_PAGE"
    if types & {"newsarticle", "article", "reportagenewsarticle", "analysisnewsarticle", "liveblogposting"} and _has_substantive_article_identity(raw):
        return "ARTICLE_DETAIL"
    if raw.get("links") and not raw.get("published_at") and len(raw.get("links") or []) >= 2:
        return "LISTING_PAGE"
    if raw.get("title") and raw.get("published_at") and (
        _has_substantive_article_identity(raw)
        or (not action.get("discovery_only") and not types and bool(raw.get("text") or raw.get("extracted_text")))
    ):
        return "ARTICLE_DETAIL"
    return "UNKNOWN_PAGE_TYPE"


def classify_navigation_type(raw: dict, *, action: dict | None = None) -> str | None:
    """Return a stable navigation subtype without changing evidence page type."""
    action = action or {}
    route = action.get("source_route") if isinstance(action.get("source_route"), dict) else {}
    route_type = str(route.get("route_type") or "").upper()
    page_type = classify_page_type(raw, action=action)
    if page_type == "CATEGORY_PAGE":
        return "CATEGORY_PAGE"
    # A fetched child/detail page may retain the parent route metadata.  Its
    # observed page shape, not navigation depth, decides whether it is still
    # a navigation surface; otherwise exact artifacts are double-counted as
    # indexes and recursively traversed.
    if not action.get("discovery_only") and raw.get("title") and (raw.get("text") or raw.get("extracted_text")) and page_type not in NAVIGATION_PAGE_TYPES:
        return None
    if int(action.get("navigation_depth", 0) or 0) > 0 and not action.get("discovery_only") and page_type == "UNKNOWN_PAGE_TYPE" and raw.get("title") and (raw.get("text") or raw.get("extracted_text")) and len(raw.get("links") or []) < 10:
        return None
    route_map = {
        "NEWS_LISTING": "NEWS_INDEX", "PRESS_RELEASES": "PRESS_RELEASE_INDEX",
        "AUDIT_PUBLICATIONS": "REPORT_INDEX", "REPORTS": "REPORT_INDEX",
        "PUBLICATIONS": "PUBLICATION_INDEX", "PROCUREMENT_RESULTS": "PROCUREMENT_LISTING",
        "SEARCH_RESULTS": "SEARCH_RESULTS_PAGE", "SERVICE_PORTAL": "OTHER_NAVIGATION",
        "NOTICES": "DOCUMENT_INDEX", "ARCHIVE": "ARCHIVE_INDEX",
    }
    if route_type in route_map:
        return route_map[route_type]
    if page_type in NAVIGATION_PAGE_TYPES:
        return page_type if page_type != "LISTING_PAGE" else "OTHER_NAVIGATION"
    return None


def _profile_type(text: str, host: str) -> str:
    value = f"{host} {text}".casefold()
    if any(marker in value for marker in ("procurement", "tender", "marchés publics", "صفقات", "طلبات العروض")):
        return "PROCUREMENT_PORTAL"
    if any(marker in value for marker in ("regulator", "régulateur", "هيئة تنظيم", "ضبط")):
        return "REGULATOR"
    if any(marker in value for marker in ("prosecution", "parquet", "public prosecutor", "النيابة العامة")):
        return "PROSECUTION_AUTHORITY"
    if any(marker in value for marker in ("audit", "cour des comptes", "افتحاص", "المجلس الأعلى للحسابات")):
        return "AUDIT_BODY"
    if any(marker in value for marker in ("court", "tribunal", "محكمة")):
        return "COURT"
    if any(marker in value for marker in ("education", "university", "التعليم", "جامعة")):
        return "EDUCATION_AUTHORITY"
    if any(marker in value for marker in ("health", "hospital", "santé", "صحة")):
        return "HEALTH_AUTHORITY"
    if any(marker in value for marker in ("transport", "rail", "airport", "نقل", "مطار")):
        return "TRANSPORT_OPERATOR"
    if any(marker in value for marker in _SERVICE_MARKERS):
        return "PUBLIC_SERVICE_OPERATOR"
    if any(marker in value for marker in _INSTITUTION_MARKERS) or host.endswith((".gov", ".gov.ma", ".ac.ma")):
        return "PUBLIC_INSTITUTION"
    return "OTHER_INSTITUTION"


def resolve_institution_identity(raw: dict, *, known_profile: dict | None = None) -> dict:
    """Resolve identity/navigation facts separately from evidence role."""
    metadata = raw.get("article_metadata") if isinstance(raw.get("article_metadata"), dict) else {}
    publisher = metadata.get("publisher") if isinstance(metadata.get("publisher"), dict) else {}
    profile = known_profile if isinstance(known_profile, dict) else (raw.get("publisher_profile") if isinstance(raw.get("publisher_profile"), dict) else {})
    host = (urlsplit(str(raw.get("canonical_url") or raw.get("url") or "")).hostname or "").casefold()
    canonical = str(profile.get("canonical_domain") or publisher.get("canonical_domain") or host).casefold()
    site_name = publisher.get("name") or profile.get("canonical_publisher_name") or (metadata.get("signals") or {}).get("og_site_name") or raw.get("publisher")
    text = _text(raw)
    public_signal = (
        canonical.endswith((".gov", ".gov.ma", ".ac.ma"))
        or canonical in _VERIFIED_OFFICIAL_PORTAL_DOMAINS
        # Article body text can describe an institution without establishing
        # ownership of the publishing host.  Only host/profile metadata may
        # resolve identity here; observed page facts remain separate.
        or any(marker in str(site_name or "").casefold() for marker in _INSTITUTION_MARKERS)
    )
    known = bool(profile.get("canonical_domain") or profile.get("identity_state") == "PUBLISHER_PROFILE_RESOLVED")
    if known or public_signal:
        state = "INSTITUTION_IDENTITY_RESOLVED"
    elif host:
        state = "CANONICAL_DOMAIN_UNRESOLVED"
    else:
        state = "INSTITUTION_IDENTITY_UNRESOLVED"
    relationship = "CANONICAL_HOST"
    if host and canonical and host != canonical:
        relationship = "SUBDOMAIN_OF_CANONICAL" if host.endswith("." + canonical) else "PAGE_OWNERSHIP_UNRESOLVED"
    profile_type = "OFFICIAL_NATIONAL_PORTAL" if (
        canonical in _VERIFIED_OFFICIAL_PORTAL_DOMAINS
        or "official-national-portal" in str((known_profile or {}).get("verification_provenance") or "").casefold()
    ) else _profile_type(text, canonical)
    return {
        "state": state,
        "host": host or None,
        "canonical_institution_domain": canonical or None,
        "institution_name": str(site_name).strip() if site_name else None,
        "profile_type": profile_type,
        "relationship": relationship,
        "relationship_evidence": "canonical_profile_or_first_party_metadata" if known else "domain_and_page_signals" if public_signal else None,
        "identity_confidence": "HIGH" if known else "MEDIUM" if public_signal else "LOW",
        "evidence_role": "UNRESOLVED",
    }


def _link_records(raw: dict) -> list[dict]:
    values = list(raw.get("links") or [])
    text = str(raw.get("text") or raw.get("extracted_text") or "")
    values.extend((url, label) for label, url in re.findall(r"\[([^\]]{2,160})\]\((https?://[^)]+)\)", text))
    values.extend((url, "") for url in re.findall(r"https?://[^\s)\]>]+", text))
    items = []
    seen = set()
    for position, item in enumerate(values):
        if isinstance(item, dict):
            url, label = item.get("url") or item.get("href"), item.get("text") or item.get("title") or ""
            # Image anchors often precede the title anchor for the same URL.
            # Use the independently parsed literal title, never the URL slug.
            if str(label).casefold() in {"", "read more", "lire la suite", "اقرأ المزيد", "المزيد"} and isinstance(item.get("publication_link"), dict):
                label = item["publication_link"].get("label") or ""
            surrounding = item.get("surrounding_text") or item.get("context") or ""
            section = item.get("section") or item.get("section_name")
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            url, label = str(item[0]), str(item[1])
            surrounding, section = "", None
        else:
            url, label = str(item), ""
            surrounding, section = "", None
        if not isinstance(url, str):
            continue
        url = urljoin(str(raw.get("canonical_url") or raw.get("url") or ""), url.strip())
        if not url.startswith("https://"):
            continue
        # A bound publication candidate carries an exact request destination.
        # Normalized identities may deduplicate, but must not rewrite transport.
        assessment = item.get("publication_link") if isinstance(item, dict) else None
        canonical = url if isinstance(assessment, dict) and assessment.get("url") == url else normalize_url(url)
        if canonical in seen:
            continue
        seen.add(canonical)
        parsed = urlsplit(canonical)
        items.append({
            "href": canonical, "anchor_text": str(label).strip(),
            "surrounding_text": str(surrounding or "").strip(),
            "link_position": position, "section": section,
            "listing_date": item.get("listing_date") if isinstance(item, dict) else None,
            "publication_link": item.get("publication_link") if isinstance(item, dict) else None,
            "target_domain": (parsed.hostname or "").casefold(),
        })
    return items


def _link_items(raw: dict) -> list[tuple[str, str]]:
    return [(item["href"], item["anchor_text"]) for item in _link_records(raw)]


def _possible_date(text: str) -> str | None:
    value = str(text or "")
    match = re.search(r"\b(20\d{2}[-/]\d{1,2}[-/]\d{1,2})\b|\b(\d{1,2}\s+[A-Za-zÀ-ÿ]{2,12}\.?\s+20\d{2})\b|\b(20\d{2})\b", value, flags=re.I)
    if not match:
        return None
    direct = next((group for group in match.groups() if group), None)
    if not direct or re.fullmatch(r"20\d{2}", direct):
        return direct
    if re.fullmatch(r"20\d{2}[-/]\d{1,2}[-/]\d{1,2}", direct):
        try:
            from datetime import date
            year, month, day = (int(part) for part in re.split(r"[-/]", direct))
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    day, month, year = re.match(r"(\d{1,2})\s+([A-Za-zÀ-ÿ]{2,12})\.?\s+(20\d{2})", direct, flags=re.I).groups()
    months = {"jan":1,"janv":1,"january":1,"févr":2,"fevr":2,"fév":2,"fev":2,"feb":2,"february":2,"mars":3,"mar":3,"march":3,"avr":4,"apr":4,"april":4,"mai":5,"may":5,"juin":6,"jun":6,"june":6,"juil":7,"jul":7,"july":7,"août":8,"aout":8,"aug":8,"august":8,"sept":9,"sep":9,"september":9,"oct":10,"october":10,"nov":11,"november":11,"déc":12,"dec":12,"december":12}
    month_number = months.get(month.casefold().rstrip("."))
    if not month_number:
        return None
    try:
        from datetime import date
        return date(int(year), month_number, int(day)).isoformat()
    except ValueError:
        return None


def _artifact_family_for_link(label: str, url: str, expected: str | None) -> tuple[str | None, str]:
    haystack = f"{label} {url}".casefold()
    if not expected:
        return None, "UNSPECIFIED"
    markers = _ARTIFACT_MARKERS.get(str(expected).upper(), ())
    overlap = sum(marker.casefold() in haystack for marker in markers)
    if overlap:
        return str(expected).upper(), "EXACT_ARTIFACT_MATCH" if overlap >= 2 else "STRONG_ARTIFACT_CANDIDATE"
    # A document extension is a useful bounded hint, but not an evidence role.
    if re.search(r"\.(?:pdf|docx?|xlsx?|csv)(?:$|[?#])", url, flags=re.I):
        return str(expected).upper(), "STRONG_ARTIFACT_CANDIDATE"
    return None, "WEAK_ARTIFACT_CANDIDATE"


def _service_target_type(label: str, url: str) -> str:
    """Classify a service link for bounded retrieval prioritization only."""
    text = f"{label} {url}".casefold()
    if label.strip().casefold() in {"français", "العربية", "english", "español", "ⵜⴰⵎⴰⵣⵉⵖⵜ"}:
        return "LANGUAGE_VARIANT"
    if re.search(r"(?:[?&](?:page|pageno)=\d+|/page/\d+)$", url, flags=re.I) or label.strip().isdigit():
        return "PAGINATION"
    if any(marker in text for marker in ("general public", "businesses", "professionals", "digital-services", "services-numeriques")):
        return "GENERIC_CATEGORY"
    if any(marker in text for marker in ("access service", "start procedure", "apply", "application", "portal", "service", "prestation", "demande", "منصة", "خدمة", "طلب", "استفادة")):
        return "SERVICE_ENDPOINT" if urlsplit(url).hostname and "." in (urlsplit(url).hostname or "") else "APPLICATION_PORTAL"
    if any(marker in text for marker in ("notice", "procedure", "deadline", "registration", "inscription", "avis", "annonce", "إشعار", "مسطرة", "آخر أجل")):
        return "SERVICE_DETAIL"
    return "UNRELATED_LINK"


def extract_listing_child_links(raw: dict, *, semantic_target: str | None, edition_date: str | None, maximum: int = 8, expected_artifact_family: str | None = None, anchors: object = None, substantive_html_only: bool = False) -> list[dict]:
    """Extract and rank only a bounded set of likely detail/artifact links."""
    parent = normalize_url(str(raw.get("canonical_url") or raw.get("url") or ""))
    parent_host = urlsplit(parent).hostname or ""
    target = str(semantic_target or "").upper()
    markers = _ACCOUNTABILITY_MARKERS if target == "ACCOUNTABILITY" else _SERVICE_MARKERS if target == "SERVICE" else _INSTITUTION_MARKERS
    candidates = []
    anchor_text = " ".join(str(item or "") for item in (anchors or []))
    for record in _link_records(raw):
        url, label = record["href"], record["anchor_text"]
        from dragon.publication_navigation import excluded_link_type
        link_assessment = record.get("publication_link") or {}
        if substantive_html_only and (link_assessment.get("page_type") != "SUBSTANTIVE_PUBLICATION" or link_assessment.get("resource_type") != "HTML"):
            continue
        link_type = link_assessment.get("page_type") or excluded_link_type(url, label)
        if link_type and link_type not in {"UNKNOWN_PAGE_TYPE", "SUBSTANTIVE_PUBLICATION"}:
            continue
        host = urlsplit(url).hostname or ""
        path = urlsplit(url).path.casefold()
        if url == parent or label.casefold() in _NAVIGATION_NOISE or path in {"", "/"}:
            continue
        # Score the link's own label/path only.  Reusing the entire listing
        # body here makes every navigation link inherit unrelated semantic and
        # date markers from neighboring stories (for example, a "call us"
        # page can outrank a real service notice).  Parent-page context remains
        # discovery metadata, never a fact about each child artifact.
        haystack = f"{label} {record.get('surrounding_text') or ''} {url}".casefold()
        score = 0
        reasons = []
        overlap = sum(marker.casefold() in f"{label} {record.get('surrounding_text') or ''} {path}".casefold() for marker in markers)
        if overlap:
            score += min(6, overlap * 2); reasons.append("SEMANTIC_FUNCTION_MATCH")
        if re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}\s+[A-Za-zÀ-ÿ]+\.?\s+\d{4}", label):
            score += 2; reasons.append("DATE_SIGNAL")
        date_signal = record.get("listing_date") or {}
        candidate_date = date_signal.get("normalized") or _possible_date(label)
        # A bare year/range is a reporting period, not a publication date.
        if candidate_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", candidate_date):
            candidate_date = None
        if candidate_date and edition_date and candidate_date[:4] == str(edition_date)[:4]:
            score += 2; reasons.append("EDITION_YEAR_SIGNAL")
        if edition_date and str(edition_date)[:7] in label:
            score += 2; reasons.append("EDITION_WINDOW_SIGNAL")
        if host == parent_host:
            score += 2; reasons.append("FIRST_PARTY_HOST")
        family, candidate_class = _artifact_family_for_link(f"{label} {record.get('surrounding_text') or ''}", url, expected_artifact_family)
        target_type = _service_target_type(label, url) if target == "SERVICE" else None
        if target_type in {"LANGUAGE_VARIANT", "PAGINATION", "UNRELATED_LINK"}:
            continue
        if target_type == "GENERIC_CATEGORY":
            score -= 3
        if family:
            score += 4 if candidate_class == "EXACT_ARTIFACT_MATCH" else 2
            reasons.append(candidate_class)
        if anchor_text and any(token.casefold() in haystack for token in re.findall(r"[\w\u0600-\u06ff]{4,}", anchor_text)):
            score += 1; reasons.append("NEED_ANCHOR_MATCH")
        if any(token in path for token in ("notice", "decision", "report", "detail", "communique", "annonce", "a4", "pdf", "document")):
            score += 2; reasons.append("DETAIL_OR_ARTIFACT_PATH")
        if score <= 0:
            continue
        extension = (urlsplit(url).path.rsplit(".", 1)[-1].casefold() if "." in urlsplit(url).path.rsplit("/", 1)[-1] else None)
        stale = bool(edition_date and candidate_date and candidate_date[:4] < str(edition_date)[:4])
        candidates.append({
            "url": url, "label": label or urlsplit(url).path.rsplit("/", 1)[-1],
            "score": score, "reasons": reasons, "host": host,
            "parent_url": parent, "navigation_depth": 2,
            "page_type": "UNKNOWN_PAGE_TYPE", "discovery_only": True,
            "publication_link": link_assessment,
            "href": url, "anchor_text": label, "surrounding_text": record.get("surrounding_text") or "",
            "link_position": record.get("link_position"), "section": record.get("section"),
            "target_domain": host, "same_domain": host == parent_host or host.endswith("." + parent_host),
            "file_extension": extension, "possible_document_type": family,
            "candidate_type": target_type,
            "possible_date": candidate_date,
            "date_provenance": date_signal or {"source": "ANCHOR_DATE_HINT", "kind": "UNSPECIFIED_DATE_HINT"},
            "reporting_period_hint": re.findall(r"\b20\d{2}(?:[-–]20\d{2})?\b", label),
            "semantic_relevance": overlap,
            "anchor_relevance": bool(anchor_text and any(token.casefold() in haystack for token in re.findall(r"[\w\u0600-\u06ff]{4,}", anchor_text))),
            "possible_reference_number": next((re.sub(r"^\s*(?:N°|No\.?|REF|رقم)\s*", "", value, flags=re.I) for value in re.findall(r"\b(?:N°|No\.?|REF|رقم)\s*[-:/A-Za-z0-9]+", f"{label} {record.get('surrounding_text')}", flags=re.I)), None),
            "candidate_class": candidate_class,
            "current_window_signal": "STALE" if stale else "UNKNOWN",
        })
    # Semantic/explicit need relevance dominates date; freshness orders relevant
    # items before artifact-strength tie breaks. Unknown dates stay eligible.
    candidates.sort(key=lambda item: (
        -int(not target and item["publication_link"].get("page_type") == "SUBSTANTIVE_PUBLICATION"),
        -int(item["anchor_relevance"]), -int(bool(item["semantic_relevance"])),
        -int(item["publication_link"].get("page_type") == "SUBSTANTIVE_PUBLICATION"),
        0 if item.get("possible_date") and edition_date and item["possible_date"] <= edition_date and item["date_provenance"].get("kind") == "LISTING_ITEM_DATE" else 1,
        -(int(item["possible_date"].replace("-", "")) if item.get("possible_date") and edition_date and item["possible_date"] <= edition_date else 0),
        -item["score"], item["url"]))
    return candidates[:maximum]


def select_listing_child_link(raw: dict, *, semantic_target: str | None, edition_date: str | None, expected_artifact_family: str | None = None, anchors: object = None, substantive_html_only: bool = False) -> dict | None:
    return (extract_listing_child_links(raw, semantic_target=semantic_target, edition_date=edition_date, maximum=1, expected_artifact_family=expected_artifact_family, anchors=anchors, substantive_html_only=substantive_html_only) or [None])[0]


def document_attachment_candidates(raw: dict, *, expected_artifact_family: str | None) -> list[dict]:
    """Rank same-host PDF attachments separately from site navigation links.

    These are acquisition candidates only. URL authorization and qualification
    still run at dispatch and after extraction respectively.
    """
    if not expected_artifact_family:
        return []
    host = urlsplit(str(raw.get("canonical_url") or raw.get("url") or "")).hostname
    links = [item for item in _link_records(raw)
             if urlsplit(item["href"]).hostname == host
             and urlsplit(item["href"]).scheme == "https"
             and urlsplit(item["href"]).path.casefold().endswith(".pdf")]
    page = {**raw, "links": [{"url": item["href"], "text": item["anchor_text"]} for item in links]}
    return extract_listing_child_links(page, semantic_target=None, edition_date=None,
                                      expected_artifact_family=expected_artifact_family)
