"""Offline publication-link assessment. Parent markup is discovery, never evidence.

Positive page typing requires link-local publication structure, not URL shape.
Every result binds a literal anchor and its locator to the original parent bytes.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import unquote, urljoin, urlsplit

from lxml import html

from dragon.discovery import assess_source_url


def exact_public_url(url: str) -> bool:
    """Reject lossy/ambiguous request targets without DNS or normalization."""
    if not isinstance(url, str):
        return False
    try:
        decoded = unquote(url, errors="strict")
        return bool(url and not re.search(r"\s", url) and not re.search(r"[<>\"'\\\x00-\x1f\x7f]", decoded)
                    and not re.search(r"%(?![0-9a-fA-F]{2})", url)
                    and assess_source_url(url, resolve_dns=False)["state"] != "URL_UNSAFE")
    except (ValueError, UnicodeError):
        return False


def excluded_link_type(url: str, label: str) -> str | None:
    """Negative hints may veto a link; their absence never proves a detail page."""
    path = unquote(urlsplit(url).path).casefold()
    text = " ".join(label.casefold().split())
    if re.search(r"(?:sitemap|plan-du-site|خريطة[- ]الموقع)", path + " " + text):
        return "SITEMAP"
    if re.search(r"(?:glossary|glossaire|concepts-et-definitions|معجم)", path + " " + text):
        return "GLOSSARY"
    if re.search(r"/(?:tag|category|categories|rubrique|topics|search|archives?)(?:/|$)", path):
        return "NAVIGATION_INDEX"
    if text in {"home", "accueil", "الرئيسية", "الأخبار الرئيسية‎", "الأخبار الرئيسية",
                "actualités", "news", "publications", "press releases", "annonces", "إعلانات"}:
        return "NAVIGATION_INDEX"
    if re.search(r"/(?:login|privacy|contact|about|about-us|qui-sommes-nous|legal-notice|conditions-generales)(?:[/._\-]|$)", path):
        return "ADMINISTRATIVE_PAGE"
    return None


def publication_link_candidates(body: bytes, *, parent_url: str) -> list[dict]:
    """Assess actual anchors, retaining excluded/unresolved links for discovery.

    A titled article/schema item or single-target image/title carousel item is
    pre-dispatch evidence of a publication link. This does not verify the
    destination's response, date, origin, claims or eventual qualification.
    """
    tree = html.fromstring(body.decode("utf-8", errors="replace"))
    bases = tree.xpath("//base[@href]/@href")
    digest = hashlib.sha256(body).hexdigest()
    candidates: dict[str, dict] = {}
    for position, anchor in enumerate(tree.xpath("//a[@href]")):
        literal = anchor.get("href")
        # Do not silently resolve a relative link against a conflicting or
        # ambiguous HTML base declaration. Absolute links remain literal.
        if bases and not urlsplit(literal).scheme and any(urljoin(parent_url, b) != parent_url for b in bases):
            continue
        url = urljoin(parent_url, literal)
        label = " ".join(anchor.text_content().split())
        original_label = label
        title = " ".join((anchor.get("title") or "").split())
        detail_label = label.casefold() in {"", "read more", "lire la suite", "اقرأ المزيد", "المزيد"}
        if detail_label and title:
            label = title
        if not exact_public_url(url):
            continue
        ancestors = list(anchor.iterancestors())
        navigation = any(a.tag in {"nav", "header", "footer"} or a.get("role") == "navigation"
                         or re.search(r"(?:^|[\s_-])(?:menu|navbar)(?:$|[\s_-])", a.get("class", ""), re.I)
                         for a in ancestors)
        page_type = excluded_link_type(url, label)
        signals = []
        informative = len(label) >= 24 and len(label.split()) >= 4
        if not page_type and navigation:
            page_type = "OTHER_NAVIGATION"
        if not page_type and informative:
            for item in ancestors[:4]:
                schema = (item.get("itemtype") or "").rsplit("/", 1)[-1]
                publication_item = item.tag == "article" or schema in {"Article", "NewsArticle", "Report"}
                image_item = "carousel-item" in item.get("class", "").split() and item.xpath(".//img")
                # A generic detail link is interpretable only when its title
                # exactly matches one local heading in a single-target item.
                headings = item.xpath(".//h1 | .//h2 | .//h3 | .//h4 | .//h5 | .//h6") if detail_label and title else []
                heading_detail = len(headings) == 1 and " ".join(headings[0].text_content().split()) == title
                if not publication_item and not image_item and not heading_detail:
                    continue
                targets = {urljoin(parent_url, a.get("href")) for a in item.xpath(".//a[@href]")}
                if targets != {url}:
                    continue
                if publication_item:
                    signals.append("SINGLE_TARGET_PUBLICATION_ITEM")
                elif image_item:
                    signals.append("SINGLE_TARGET_TITLED_IMAGE_ITEM")
                elif heading_detail:
                    signals.append("SINGLE_TARGET_HEADING_DETAIL_LINK")
                if signals:
                    break
        if not page_type:
            page_type = "SUBSTANTIVE_PUBLICATION" if signals else "UNKNOWN_PAGE_TYPE"
        path = urlsplit(url).path
        extension = path.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        declared = (anchor.get("type") or "").lower()
        resource = ("HTML" if extension in {"html", "htm", "xhtml"} or declared in {"text/html", "application/xhtml+xml"}
                    or (signals and not extension) else "UNKNOWN")
        if (anchor.get("download") is not None or declared and declared not in {"text/html", "application/xhtml+xml"}
                or extension in {"pdf", "zip", "jpg", "png", "xml", "csv", "doc", "docx", "xls", "xlsx", "js", "css"}):
            resource = "NON_HTML"
        # An extensionless navigation route can be explicitly approved as a
        # discovery page. It never becomes a substantive conditional request.
        if page_type not in {"UNKNOWN_PAGE_TYPE", "SUBSTANTIVE_PUBLICATION"} and not extension and resource != "NON_HTML":
            resource = "HTML"
        record = {"url": url, "label": label, "literal_href": literal,
                  "original_anchor_text": original_label,
                  "parent_url": parent_url, "parent_sha256": digest,
                  "anchor_locator": tree.getroottree().getpath(anchor),
                  "anchor_position": position,
                  "page_type": page_type, "resource_type": resource,
                  "signals": signals, "discovery_only": True,
                  "date": None, "date_provenance": None}
        # A single-target item's explicit date stays local to that item.
        if signals:
            dates = item.xpath(".//time")
            if len(dates) == 1:
                record["date"] = dates[0].get("datetime") or " ".join(dates[0].text_content().split())
                record["date_provenance"] = "SINGLE_TARGET_ITEM_TIME"
        previous = candidates.get(url)
        if previous is None or (len(signals), len(label)) > (len(previous["signals"]), len(previous["label"])):
            candidates[url] = record
    return list(candidates.values())


def rank_publication_candidates(candidates: list[dict], *, topic_terms=()) -> list[dict]:
    """Prefer relevant, structurally identified HTML publications; retain others."""
    def rank(c):
        relevant = sum(str(term).casefold() in c["label"].casefold() for term in topic_terms)
        eligible = c["page_type"] == "SUBSTANTIVE_PUBLICATION" and c["resource_type"] == "HTML"
        return (-int(eligible), -relevant, -int(bool(c.get("date"))), c["anchor_position"])
    return sorted(candidates, key=rank)
