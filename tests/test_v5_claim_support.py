from dragon.claim_support import normalize_claim, resolve_claim_support
import arabic_reshaper


def test_direct_support_returns_exact_paragraph_locator():
    result = resolve_claim_support({"text": "The Institution issued circular X on 2026-09-10."}, claim="Institution issued circular X")
    assert result["support_type"] == "DIRECT_SUPPORT"
    assert result["locator"] == {"paragraph": 1}


def test_context_only_does_not_support_unstated_issuance():
    result = resolve_claim_support({"text": "The controversy concerned a possible circular and public reaction."}, claim="Institution issued circular X")
    assert result["support_type"] == "NO_SUPPORT"
    assert result["locator"] is None


def test_negation_is_contradictory_not_direct_support():
    result = resolve_claim_support({"text": "The Institution did not issue circular X."}, claim="Institution issued circular X")
    assert result["support_type"] == "CONTRADICTS"
    assert result["locator"] == {"paragraph": 1}


def test_allegation_and_modality_are_not_direct_support():
    alleged = resolve_claim_support({"text": "Opposition alleges Institution issued circular X."}, claim="Institution issued circular X")
    assert alleged["support_type"] == "PARTIAL_SUPPORT"
    modal = resolve_claim_support({"text": "The Institution may issue circular X."}, claim="Institution issued circular X")
    assert modal["support_type"] == "AMBIGUOUS"


def test_numeric_equivalence_is_supported_but_mismatch_is_ambiguous():
    equivalent = resolve_claim_support({"text": "The report records 1 200 million dirhams in spending."}, claim="The report records 1.2 billion dirhams in spending")
    assert equivalent["support_type"] == "DIRECT_SUPPORT"
    mismatch = resolve_claim_support({"text": "The report records 1.5 billion dirhams in spending."}, claim="The report records 1.2 billion dirhams in spending")
    assert mismatch["support_type"] == "AMBIGUOUS"
    assert mismatch["reason"] == "NUMERIC_MISMATCH"


def test_date_and_tense_are_not_collapsed():
    result = resolve_claim_support({"text": "The service will open on September 20."}, claim="The service opened on September 20")
    assert result["support_type"] in {"NO_SUPPORT", "AMBIGUOUS"}
    assert result["support_type"] != "DIRECT_SUPPORT"


def test_shared_terms_with_a_different_predicate_do_not_prove_the_claim():
    result = resolve_claim_support({"text": "Audit Authority withdrew the Meknes procurement audit report."}, claim="Audit Authority published the Meknes procurement audit report")
    assert result["support_type"] != "DIRECT_SUPPORT"


def test_ambiguous_comma_decimal_is_not_guessed():
    result = resolve_claim_support({"text": "The report records 1,2 million dirhams in spending."}, claim="The report records 12 million dirhams in spending")
    assert result["support_type"] != "DIRECT_SUPPORT"


def test_percent_units_and_negated_tail_are_not_erased():
    assert resolve_claim_support({"text": "The report records 100 people in the survey."}, claim="The report records 100% in the survey")["support_type"] != "DIRECT_SUPPORT"
    result = resolve_claim_support({"text": "Audit Authority published the procurement audit report is false."}, claim="Audit Authority published the procurement audit report")
    assert result["support_type"] == "AMBIGUOUS"


def test_french_denial_attribution_and_modality_cannot_be_direct_support():
    claim = "Le Conseil a publié le rapport annuel"
    for text in ("Il est faux que le Conseil a publié le rapport annuel.",
                 "Selon un communiqué, le Conseil a publié le rapport annuel.",
                 "Le Conseil pourrait avoir publié le rapport annuel."):
        assert resolve_claim_support({"text": text}, claim=claim)["support_type"] != "DIRECT_SUPPORT"


def test_structured_list_recovers_locator_when_body_extraction_lost_support():
    result = resolve_claim_support(
        {"text": "Summary omitted the operative row.", "structured_fields": {"rows": [{"issuer": "Institution", "action": "issued circular X"}]}},
        claim="Institution issued circular X",
    )
    assert result["support_type"] == "DIRECT_SUPPORT"
    assert result["locator"] == {"structure": "rows", "index": 1}
    assert result["passage"] == "Institution issued circular X"
    assert result["diagnosis"] == "SUPPORT_PRESENT_EXTRACTION_LOSS"


def test_attributed_portal_copy_is_partial_and_preserves_claim_components():
    result = resolve_claim_support({"text": "According to MAP, the Institution issued circular X."}, claim="Institution issued circular X")
    assert result["support_type"] == "PARTIAL_SUPPORT"
    assert normalize_claim("Institution issued circular X")["tokens"]


def test_arabic_continuity_does_not_claim_contradiction_or_direct_support():
    claim = "المغرب يسبق إسبانيا إلى تصنيع بطاريات السيارات الكهربائية ويعزز موقعه الصناعي نحو السوق الأوروبية"
    text = "نجح مصنع مجموعة غوشن بمدينة القنيطرة في دخول مرحلة الإنتاج، واضعا المملكة في واجهة المنافسة الأوروبية في مجال بطاريات السيارات الكهربائية، وذلك في وقت لا تزال فيه مشاريع صناعية إسبانية كبرى تنتظر استكمال أشغالها."
    result = resolve_claim_support({"text": text}, claim=claim)
    assert result["support_type"] == "AMBIGUOUS"
    assert result["reason"] == "NEGATION_SCOPE_UNRESOLVED"


def test_continuity_does_not_hide_explicit_negation():
    result = resolve_claim_support({"text": "Institution did not issue circular X, while service لا تزال مستمرة."}, claim="Institution issued circular X")
    assert result["support_type"] == "CONTRADICTS"


def test_presentation_forms_do_not_hide_arabic_negation():
    passage = arabic_reshaper.reshape("وزارة التربية لم تعلن فتح التسجيل للمتقدمين")
    result = resolve_claim_support({"text": passage}, claim="وزارة التربية تعلن فتح التسجيل للمتقدمين")
    assert result["support_type"] != "DIRECT_SUPPORT"
