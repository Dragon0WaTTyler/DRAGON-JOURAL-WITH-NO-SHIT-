"""Synthetic bilingual claims and source passages, kept separate from real evidence."""
from dragon.claim_support import resolve_claim_support


def raw(line):
    return {"text": line, "structured_fields": {"pdf_pages": [{"page": 3, "text": line}]}}


def test_explicit_bilingual_fields_match_and_preserve_original():
    claim = "نشرت Audit Authority تقرير التدقيق رقم ١٢٣ بتاريخ ٢٠٩٩-٠١-٠٢"
    passage = "Audit Authority a publié le rapport d'audit n° 123 le 2099-01-02."
    result = resolve_claim_support(raw(passage), claim=claim)
    assert result["support_type"] == "DIRECT_SUPPORT"
    assert result["passage"] == passage
    assert result["locator"] == {"page": 3, "line": 1}
    assert result["grounding"] == {"source_language": "fr", "claim_language": "ar", "method": "CLOSED_BILINGUAL_GRAMMAR_V1",
                                   "entity": "Audit Authority", "predicate": "PUBLISHED_AUDIT_REPORT", "document_number": "123",
                                   "event_date": "2099-01-02", "numeral_normalization": "UNICODE_DECIMAL_DIGITS_TO_ASCII"}


def test_changed_number_date_actor_or_negation_is_never_supported():
    claim = "نشرت Audit Authority تقرير التدقيق رقم ١٢٣ بتاريخ ٢٠٩٩-٠١-٠٢"
    for passage in ["Audit Authority a publié le rapport d'audit n° 124 le 2099-01-02.",
                    "Audit Authority a publié le rapport d'audit n° 123 le 2099-01-03.",
                    "Other Authority a publié le rapport d'audit n° 123 le 2099-01-02.",
                    "Audit Authority n'a pas publié le rapport d'audit n° 123 le 2099-01-02.",
                    "Audit Authority a publié le rapport d'audit n° 12� le 2099-01-02."]:
        assert resolve_claim_support(raw(passage), claim=claim)["support_type"] != "DIRECT_SUPPORT"


def test_many_shared_latin_words_do_not_bridge_an_unsupported_translation():
    claim = "أغلقت Audit Authority Meknes Services International التسجيل"
    passage = "Audit Authority Meknes Services International a ouvert les inscriptions."
    assert resolve_claim_support(raw(passage), claim=claim)["support_type"] != "DIRECT_SUPPORT"


def test_council_alias_and_two_exact_parties_ground_concentration_claim():
    claim = "نشر مجلس المنافسة بلاغا بشأن مشروع تركيز اقتصادي بين Maghreb Energies SA و Nord Batterie SAS"
    source = "Le Conseil de la concurrence a publié un communiqué sur un projet de concentration économique entre Maghreb Energies SA et Nord Batterie SAS."
    result = resolve_claim_support(raw(source), claim=claim)
    assert result["support_type"] == "DIRECT_SUPPORT"
    assert result["locator"] == {"page": 3, "line": 1}
    assert result["passage"] == source
    assert result["grounding"]["entity_provenance"] == "BUILTIN_EXACT_AUTHORITY_ALIAS"
    assert result["grounding"]["parties"] == ["Maghreb Energies SA", "Nord Batterie SAS"]


def test_council_concentration_does_not_guess_other_parties_or_negation():
    claim = "نشر مجلس المنافسة بلاغا بشأن مشروع تركيز اقتصادي بين Maghreb Energies SA و Nord Batterie SAS"
    for source in [
        "Le Conseil de la concurrence a publié un communiqué sur un projet de concentration économique entre Maghreb Energies SA et Autre Batterie SAS.",
        "Le Conseil de la concurrence n'a pas publié un communiqué sur un projet de concentration économique entre Maghreb Energies SA et Nord Batterie SAS.",
        "Le Conseil de la concurrence a publié un communiqué sur un projet de concentration économique entre Nord Batterie SAS et Maghreb Energies SA.",
    ]:
        assert resolve_claim_support(raw(source), claim=claim)["support_type"] != "DIRECT_SUPPORT"


def test_council_party_identifiers_are_preserved():
    claim = "نشر مجلس المنافسة بلاغا بشأن مشروع تركيز اقتصادي بين Maghreb 123 SA و Nord Batterie SAS"
    source = "Le Conseil de la concurrence a publié un communiqué sur un projet de concentration économique entre Maghreb 123 SA et Nord Batterie SAS."
    result = resolve_claim_support(raw(source), claim=claim)
    assert result["support_type"] == "DIRECT_SUPPORT"
    assert result["grounding"]["numbers"] == ["123"]
    passage = "Audit Authority Meknes Services International a ouvert les inscriptions numéro ١٢٣."
    assert resolve_claim_support(raw(passage), claim=claim)["support_type"] != "DIRECT_SUPPORT"
