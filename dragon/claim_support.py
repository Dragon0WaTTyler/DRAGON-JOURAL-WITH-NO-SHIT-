"""Deterministic exact-claim support matching.

The resolver only locates candidate passages and classifies their linguistic
relationship to a requested proposition.  It never assigns a source role or
promotes evidence; callers must still apply the normal publisher, temporal,
event, and claim policies.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import date
import re
import unicodedata
from typing import Any


_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "that", "this", "is", "was", "were", "are", "be", "by", "as", "at", "from", "into", "de", "des", "du", "la", "le", "les", "et", "en", "dans", "pour", "par", "que", "من", "في", "على", "إلى", "عن", "و", "ال", "هو", "هي", "تم", "قد", "أن", "إن",
}
_NEGATION = re.compile(r"\b(?:not|no|never|didn't|did not|denied|deny|denies|رفض|تنفي|نفى|لم|لن|لا)\b", re.I)
_MODAL = re.compile(r"\b(?:may|might|could|will|would|plans? to|planned to|expects? to|expected to|proposes? to|proposed to|pourrait|devrait|envisage|prévoit|قد|ربما|سوف|سي|ينوي|يعتزم|متوقع|مقترح)\b", re.I)
_ATTRIBUTION = re.compile(r"\b(?:according to|reported by|reports that|alleged(?:ly)?|alleges?|claims? that|said|cited|selon|d['’]après|بحسب|وفقا ل|أفاد|قال|زعمت|حسب)\b", re.I)


def _tokens(value: Any) -> list[str]:
    result = []
    for token in re.findall(r"[\w\u0600-\u06ff]+(?:[-'][\w\u0600-\u06ff]+)?", unicodedata.normalize("NFKC", str(value or "")).casefold()):
        if len(token) > 2 and token not in _STOP:
            result.append(token)
    return result


# Keep each quantity intact: magnitude and currency are part of its meaning.
_QUANTITY = re.compile(
    r"(?<![\w])(?P<number>\d+(?:[.,\u066b\u066c]\d+)*(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?)"
    r"(?:\s*(?P<magnitude>milliards?|millions?|billion|bn|mn|مليار|مليون))?"
    r"(?:\s*(?P<percent>%|٪))?"
    r"(?:\s+(?:de\s+)?(?P<currency>dirhams?|dollars?|euros?|dhs?|mad|usd|eur))?",
    re.I,
)
_MAGNITUDE = {"milliard": Decimal(1000000000), "billion": Decimal(1000000000),
              "bn": Decimal(1000000000), "مليار": Decimal(1000000000),
              "million": Decimal(1000000), "mn": Decimal(1000000), "مليون": Decimal(1000000)}
_CURRENCY = {"dirham": "MAD", "dh": "MAD", "mad": "MAD", "dollar": "USD",
             "usd": "USD", "euro": "EUR", "eur": "EUR"}


def _quantity(match: re.Match) -> dict:
    original = match.group(0)
    number = match.group("number")
    magnitude = (match.group("magnitude") or "").casefold()
    magnitude = magnitude[:-1] if magnitude in {"millions", "milliards"} else magnitude
    currency = (match.group("currency") or "").casefold()
    currency = currency[:-1] if currency in {"dirhams", "dollars", "euros", "dhs"} else currency
    result = {"original_token": original, "number_token": number, "value": None,
              "magnitude": magnitude or None, "currency": _CURRENCY.get(currency),
              "unit": "PERCENT" if match.group("percent") else "CURRENCY" if currency else "NUMBER",
              "normalization": [], "status": "AMBIGUOUS"}
    # Repeated three-digit groups or grouped integers followed by a decimal
    # comma establish the convention syntactically. A single separator with
    # three trailing digits remains ambiguous; no approximate comparison.
    compact = number.replace("\u00a0", " ").replace("\u202f", " ")
    result["grouping_convention"] = None
    if re.fullmatch(r"\d{1,3}(?:\.\d{3}){2,}", compact) or re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{1,2}", compact):
        compact = compact.replace(".", "")
        result["grouping_convention"] = "DOT_THOUSANDS_DECIMAL_COMMA"
        result["normalization"].append("STRICT_THREE_DIGIT_DOT_GROUPING")
    if " " in compact:
        if not re.fullmatch(r"\d{1,3}(?: \d{3})+(?:[.,]\d{1,2})?", compact):
            return result
        compact = compact.replace(" ", "")
        result["normalization"].append("FRENCH_SPACE_THOUSANDS")
        result["grouping_convention"] = "SPACE_THOUSANDS"
    if not re.fullmatch(r"\d+(?:[.,]\d{1,2})?", compact):
        return result
    if "," in compact:
        compact = compact.replace(",", ".")
        result["normalization"].append("UNAMBIGUOUS_DECIMAL_COMMA")
    try:
        value = Decimal(compact) * _MAGNITUDE.get(magnitude, Decimal(1))
    except InvalidOperation:
        return result
    if magnitude:
        result["normalization"].append("EXACT_MAGNITUDE_MULTIPLIER")
    result.update(value=format(value, "f"), status="NORMALIZED")
    return result


def _quantities(value: Any) -> list[dict]:
    return [_quantity(match) for match in _QUANTITY.finditer(str(value or ""))]


def _numbers(value: Any) -> list[str]:
    return [item["original_token"] for item in _quantities(value)]


def _number_value(value: str) -> Decimal | None:
    match = _QUANTITY.fullmatch(value.strip())
    item = _quantity(match) if match else None
    return Decimal(item["value"]) if item and item["status"] == "NORMALIZED" else None


def normalize_claim(claim: Any) -> dict:
    """Expose deterministic claim components without inventing facts."""
    text = str(claim or "").strip()
    return {
        "text": text,
        "subject": text,
        "predicate": None,
        "object": None,
        "event_type": None,
        "actors": [],
        "numbers": _numbers(text),
        "dates": re.findall(r"\b(?:19|20)\d{2}(?:[-/]\d{1,2}(?:[-/]\d{1,2})?)?\b", text),
        "locations": [],
        "document_ids": re.findall(r"\b[A-Z]{1,5}[-/]\d{1,}[A-Z\d/-]*\b", text),
        "quoted_phrases": re.findall(r"[\"“](.*?)[\"”]", text),
        "tokens": _tokens(text),
    }


def _passages(raw: dict) -> list[dict]:
    text = str(raw.get("text") or raw.get("extracted_text") or raw.get("content") or "").strip()
    structured = raw.get("structured_fields") if isinstance(raw.get("structured_fields"), dict) else {}
    pages = structured.get("pdf_pages") if isinstance(structured.get("pdf_pages"), list) else []
    result = []
    inputs = [(item.get("page"), str(item.get("text") or "")) for item in pages if isinstance(item, dict)] if pages else [(None, text)]
    for page, body in inputs:
        passages = [part.strip() for part in re.split(r"\n\s*\n|(?<=[.!؟。])\s+(?=[A-ZÀ-ÖØ-ÞА-Я\u0600-\u06ff])", body) if part.strip()]
        for index, part in enumerate(passages, 1):
            locator = {"paragraph": index}
            if page is not None:
                locator["page"] = page
            result.append({"locator": locator, "text": part, "source": "BODY"})
    for key in ("paragraphs", "list", "items", "rows", "table_rows"):
        values = structured.get(key)
        if not isinstance(values, list):
            continue
        for index, value in enumerate(values, 1):
            content = " ".join(str(item or "") for item in value.values()) if isinstance(value, dict) else str(value or "")
            if content.strip():
                result.append({"locator": {"structure": key, "index": index}, "text": content.strip(), "source": "STRUCTURED"})
    return result


def _numeric_match(claim: str, passage: str) -> bool:
    wanted, available = _quantities(claim), _quantities(passage)
    if any(item["status"] != "NORMALIZED" for item in wanted):
        return False
    for item in wanted:
        if not any(other["status"] == "NORMALIZED" and Decimal(other["value"]) == Decimal(item["value"])
                   and other["unit"] == item["unit"] and other["currency"] == item["currency"]
                   for other in available):
            return False
    return True


def _literal_proposition_match(claim: str, passage: str) -> bool:
    """Require ordered proposition text, allowing exact numeric equivalence."""
    def canonical(value: str) -> str:
        def number(match: re.Match) -> str:
            item = _quantity(match)
            if item["status"] != "NORMALIZED":
                return " unparseablenumber "
            return f" number{format(Decimal(item['value']).normalize(), 'f')}unit{item['unit'].lower()}currency{(item['currency'] or 'none').lower()} "
        value = _QUANTITY.sub(number, unicodedata.normalize("NFKC", value).casefold())
        return " ".join(word for word in re.findall(r"[\w\u0600-\u06ff]+", value) if word not in {"a", "an", "the"})
    target, source = canonical(claim), canonical(passage)
    return bool(target and " unparseablenumber " not in " " + target + " " and " " + target + " " in " " + source + " ")


def _cross_language_support(raw: dict, target: str, components: dict) -> dict | None:
    """Match one deliberately narrow bilingual proposition, field by field.

    The grammar is not a general translation service.  Unknown actors,
    predicates, dates, document IDs, or extra wording stay unsupported.
    """
    digits = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
    claim = target.translate(digits).strip().rstrip(".؟")
    ar = re.fullmatch(r"نشرت\s+([A-Za-z][A-Za-z .'-]{1,60}?)\s+تقرير التدقيق رقم\s+(\d+)(?:\s+بتاريخ\s+(\d{4}-\d{2}-\d{2}))?", claim)
    if not ar:
        return _cross_language_concentration(raw, target, components)
    actor, identifier, event_date = ar.groups()
    if event_date:
        try:
            date.fromisoformat(event_date)
        except ValueError:
            return None
    structured = raw.get("structured_fields") if isinstance(raw.get("structured_fields"), dict) else {}
    pages = structured.get("pdf_pages") if isinstance(structured.get("pdf_pages"), list) else []
    lines = []
    if pages:
        for page in pages:
            if isinstance(page, dict):
                lines.extend((line, {"page": page.get("page"), "line": index}) for index, line in enumerate(str(page.get("text") or "").splitlines(), 1))
    else:
        lines = [(line, {"extracted_text_line": index}) for index, line in enumerate(str(raw.get("text") or raw.get("extracted_text") or "").splitlines(), 1)]
    for original, locator in lines:
        normalized = original.translate(digits).strip().rstrip(".")
        fr = re.fullmatch(r"([A-Za-z][A-Za-z .'-]{1,60}?)\s+a publié le rapport d['’]audit\s+n(?:°|o)\s*(\d+)(?:\s+le\s+(\d{4}-\d{2}-\d{2}))?", normalized, re.I)
        if not fr:
            continue
        source_actor, source_identifier, source_date = fr.groups()
        if (" ".join(actor.casefold().split()) != " ".join(source_actor.casefold().split())
                or identifier != source_identifier or event_date != source_date):
            continue
        return {"state": "CLAIM_SUPPORT_FOUND", "support_type": "DIRECT_SUPPORT", "locator": locator,
                "passage": original.strip(), "matched_terms": [], "candidate_passages": [], "claim": components,
                "diagnosis": "EXPLICIT_BILINGUAL_PROPOSITION_MATCH",
                "grounding": {"source_language": "fr", "claim_language": "ar", "method": "CLOSED_BILINGUAL_GRAMMAR_V1",
                              "entity": actor.strip(), "predicate": "PUBLISHED_AUDIT_REPORT", "document_number": identifier,
                              "event_date": event_date, "numeral_normalization": "UNICODE_DECIMAL_DIGITS_TO_ASCII"}}
    return None


def _cross_language_concentration(raw: dict, target: str, components: dict) -> dict | None:
    """Match an exact two-party Competition Council communiqué proposition.

    This built-in alias is limited to the authority's official Arabic and
    French names. Party names must occur literally, in order, in both texts.
    """
    name = r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9 .,'’&-]{1,100}?"
    ar = re.fullmatch(rf"نشر\s+مجلس المنافسة\s+بلاغا\s+بشأن\s+مشروع تركيز اقتصادي\s+بين\s+({name})\s+و\s+({name})", unicodedata.normalize("NFKC", target).strip().rstrip(".؟"))
    if not ar:
        return None
    structured = raw.get("structured_fields") if isinstance(raw.get("structured_fields"), dict) else {}
    pages = structured.get("pdf_pages") if isinstance(structured.get("pdf_pages"), list) else []
    lines = []
    if pages:
        for page in pages:
            if isinstance(page, dict):
                lines.extend((line, {"page": page.get("page"), "line": index}) for index, line in enumerate(str(page.get("text") or "").splitlines(), 1))
    else:
        lines = [(line, {"extracted_text_line": index}) for index, line in enumerate(str(raw.get("text") or raw.get("extracted_text") or "").splitlines(), 1)]
    for original, locator in lines:
        fr = re.fullmatch(rf"Le Conseil de la concurrence\s+a publié\s+un communiqué\s+sur\s+un projet de concentration économique\s+entre\s+({name})\s+et\s+({name})", unicodedata.normalize("NFKC", original).strip().rstrip("."), re.I)
        if not fr:
            continue
        parties = [" ".join(value.casefold().split()) for value in ar.groups()]
        if parties != [" ".join(value.casefold().split()) for value in fr.groups()]:
            continue
        return {"state": "CLAIM_SUPPORT_FOUND", "support_type": "DIRECT_SUPPORT", "locator": locator,
                "passage": original.strip(), "matched_terms": [], "candidate_passages": [], "claim": components,
                "diagnosis": "EXPLICIT_BILINGUAL_PROPOSITION_MATCH",
                "grounding": {"source_language": "fr", "claim_language": "ar", "method": "COUNCIL_CONCENTRATION_GRAMMAR_V1",
                              "entity": "مجلس المنافسة", "source_entity": "Conseil de la concurrence",
                              "entity_provenance": "BUILTIN_EXACT_AUTHORITY_ALIAS", "predicate": "PUBLISHED_CONCENTRATION_COMMUNIQUE",
                              "parties": list(ar.groups()), "event_date": None,
                              "numbers": re.findall(r"\d+", " ".join(ar.groups()))}}
    return None


def resolve_claim_support(raw: dict, *, claim: Any = None, claim_family: Any = None) -> dict:
    """Return bounded passage candidates and an evidence-neutral support state."""
    requested = raw.get("requested_claim") if isinstance(raw.get("requested_claim"), dict) else {}
    target = str(requested.get("text") or claim or raw.get("claim") or claim_family or raw.get("title") or "").strip()
    components = normalize_claim(target)
    target_tokens = set(components["tokens"])
    # A supplied locator is only a hint; it cannot prove a proposition. Always
    # locate and evaluate the actual fetched passage under the same rules.
    if not target_tokens:
        return {"state": "CLAIM_SUPPORT_NOT_FOUND", "support_type": "NO_SUPPORT", "locator": None, "passage": None, "matched_terms": [], "candidate_passages": [], "claim": components, "diagnosis": "TARGET_CLAIM_TOO_VAGUE"}
    bilingual = _cross_language_support(raw, target, components)
    if bilingual:
        return bilingual
    candidates = []
    for passage in _passages(raw):
        text = passage["text"]
        words = set(_tokens(text))
        matched = target_tokens & words
        # Shared Latin names or Arabic-Indic digits do not bridge languages.
        # Require substantive Arabic words to match before the monolingual
        # matcher can consider a passage for an Arabic proposition.
        arabic_tokens = {word for word in target_tokens if re.search(r"[ء-يٱ-ۓ]", word)}
        matched_arabic = arabic_tokens & matched
        if arabic_tokens and not any(re.search(r"[ء-يٱ-ۓ]", word) for word in words):
            continue
        arabic_match_weak = bool(arabic_tokens and (len(matched_arabic) < min(2, len(arabic_tokens)) or len(matched_arabic) / len(arabic_tokens) < 0.6))
        if not matched:
            continue
        ratio = len(matched) / max(1, len(target_tokens))
        if ratio < 0.34 and len(matched) < 3:
            continue
        candidates.append({**passage, "matched_terms": sorted(matched), "match_ratio": round(ratio, 3), "arabic_match_weak": arabic_match_weak})
    candidates.sort(key=lambda item: (-len(item["matched_terms"]), -item["match_ratio"], str(item["locator"])))
    if not candidates:
        return {"state": "CLAIM_SUPPORT_NOT_FOUND", "support_type": "NO_SUPPORT", "locator": None, "passage": None, "matched_terms": [], "candidate_passages": [], "claim": components, "diagnosis": "SUPPORT_GENUINELY_ABSENT"}
    best = candidates[0]
    text = best["text"]
    linguistic_text = unicodedata.normalize("NFKC", text)
    matched_terms = best["matched_terms"]
    numeric_grounding = {"source_language": raw.get("language") or "UNKNOWN", "claim_quantities": _quantities(target), "source_quantities": _quantities(text), "method": "EXACT_DECIMAL_QUANTITY_V1"}
    if not _numeric_match(target, linguistic_text):
        return {"state": "CLAIM_SUPPORT_AMBIGUOUS", "support_type": "AMBIGUOUS", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "NUMERIC_MISMATCH", "numeric_grounding": numeric_grounding, "diagnosis": "TARGET_CLAIM_TOO_SPECIFIC"}
    if re.search(r"\b(?:false|incorrect|not true|faux|fausse|inexact|inexacte)\b|غير\s+صحيح", linguistic_text, re.I):
        return {"state": "CLAIM_SUPPORT_AMBIGUOUS", "support_type": "AMBIGUOUS", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "NEGATION_SCOPE_UNRESOLVED", "diagnosis": "TARGET_CLAIM_TOO_SPECIFIC"}
    # Arabic "لا تزال" expresses continuity; its negation does not by itself
    # contradict the requested proposition. Keep its scope unresolved.
    continuity_removed = re.sub(r"\bلا\s+تزال\b", "", linguistic_text)
    if _NEGATION.search(linguistic_text) and not _NEGATION.search(continuity_removed):
        return {"state": "CLAIM_SUPPORT_AMBIGUOUS", "support_type": "AMBIGUOUS", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "NEGATION_SCOPE_UNRESOLVED", "diagnosis": "TARGET_CLAIM_TOO_SPECIFIC"}
    if _NEGATION.search(linguistic_text):
        return {"state": "CLAIM_SUPPORT_FOUND", "support_type": "CONTRADICTS", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "NEGATED_ASSERTION", "diagnosis": "CONTRADICTORY_SOURCE"}
    if _MODAL.search(linguistic_text):
        return {"state": "CLAIM_SUPPORT_AMBIGUOUS", "support_type": "AMBIGUOUS", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "MODAL_OR_FUTURE_ASSERTION", "diagnosis": "TARGET_CLAIM_TOO_SPECIFIC"}
    if _ATTRIBUTION.search(linguistic_text):
        return {"state": "CLAIM_SUPPORT_AMBIGUOUS", "support_type": "PARTIAL_SUPPORT", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "ATTRIBUTED_ASSERTION", "diagnosis": "SUPPORT_PRESENT_LOCATOR_FOUND"}
    if best.get("arabic_match_weak"):
        return {"state": "CLAIM_SUPPORT_AMBIGUOUS", "support_type": "AMBIGUOUS", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "ARABIC_PROPOSITION_MATCH_INSUFFICIENT", "diagnosis": "TARGET_CLAIM_TOO_SPECIFIC"}
    if (best["match_ratio"] >= 0.6 or len(matched_terms) >= 4) and _literal_proposition_match(target, text):
        return {"state": "CLAIM_SUPPORT_FOUND", "support_type": "DIRECT_SUPPORT", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "numeric_grounding": numeric_grounding, "normalization_provenance": ["EXACT_DECIMAL_QUANTITY_V1"] + (["UNICODE_NFKC_FOR_COMPARISON"] if linguistic_text != text else []), "diagnosis": "SUPPORT_PRESENT_EXTRACTION_LOSS" if best["source"] == "STRUCTURED" else "SUPPORT_PRESENT_LOCATOR_FOUND"}
    return {"state": "CLAIM_SUPPORT_AMBIGUOUS", "support_type": "CONTEXT_ONLY", "locator": best["locator"], "passage": text, "matched_terms": matched_terms, "candidate_passages": candidates[:5], "claim": components, "reason": "INSUFFICIENT_PROPOSITION_MATCH", "diagnosis": "CONTEXT_ONLY"}


__all__ = ["normalize_claim", "resolve_claim_support"]
