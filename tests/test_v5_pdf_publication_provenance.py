"""Synthetic offline PDF fixtures; these are not historical evidence."""
from io import BytesIO

from pypdf.generic import RectangleObject
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from pathlib import Path
import pytest
import arabic_reshaper
from bidi.algorithm import get_display

from dragon.claim_support import resolve_claim_support
from dragon.discovery import normalize_source_metadata
from dragon.structured_extraction import _pdf_publication_date, extract_structured_document
from dragon.evidence_validation import validate_exact_page


def pdf(*pages):
    out = BytesIO()
    document = canvas.Canvas(out)
    for lines in pages:
        for index, line in enumerate(lines):
            document.drawString(40, 760 - 20 * index, line)
        document.showPage()
    document.save()
    return out.getvalue()


def extract(*pages):
    return normalize_source_metadata(extract_structured_document(
        pdf(*pages), content_type="application/pdf", source_url="https://agency.example/notice.pdf",
        retrieved_at="2099-01-04T00:00:00Z"))


def test_pdf_label_and_passage_keep_real_page_locator():
    value = extract(["A cover with sufficient text for extraction."],
                    ["Date de publication: 2 janvier 2099", "Meknes audit procurement report confirms findings."])
    assert value["published_at"] == "2099-01-02"
    assert value["publication_date"]["locator"] == {"page": 2, "line": 1}
    support = resolve_claim_support(value, claim="Meknes audit procurement report confirms findings")
    assert support["support_type"] == "DIRECT_SUPPORT"
    assert support["locator"]["page"] == 2


def test_pdf_dates_conflict_or_nonpublication_do_not_resolve():
    value = extract(["Date de publication: 2 janvier 2099", "Date de publication: 3 janvier 2099"])
    assert value["published_at"] is None
    assert value["publication_date"]["precision"] == "CONFLICT"
    value = extract(["Deadline: 2 janvier 2099", "A sufficiently long notice without a publication date."])
    assert value["published_at"] is None


def test_pdf_unreadable_label_does_not_fall_back_to_other_candidate():
    value = extract(["Date de publication: 2 janvier 2099", "Date de publication: corrupted"])
    assert value["published_at"] is None
    assert value["publication_date"]["precision"] == "CONFLICT"


def test_explicit_arabic_numerals_are_normalized_without_reordering():
    value = _pdf_publication_date(["تاريخ النشر: ٢٠٩٩-٠١-٠٢"])
    assert value["raw"] == "٢٠٩٩-٠١-٠٢"
    assert value["normalized"] == "2099-01-02"
    assert _pdf_publication_date(["تاريخ النشر: ٢٠٩٩-�١-٠٢"])["normalized"] is None
    shaped = arabic_reshaper.reshape("تاريخ النشر") + ": ٢٠٩٩-٠١-٠٢"
    shaped_result = _pdf_publication_date([shaped])
    assert shaped_result["normalized"] == "2099-01-02"
    assert shaped_result["source_line"] == shaped


@pytest.mark.parametrize("raw,expected", [
    ("١٣ نونبر ٢٠٢٦", "2026-11-13"), ("٢٩ فبراير ٢٠٢٤", "2024-02-29"),
    ("5 ماي 2026", "2026-05-05"), ("٣١ دجنبر ٢٠٢٦", "2026-12-31"), ("۱۳ نونبر ۲۰۲۶", "2026-11-13"),
])
def test_explicit_arabic_month_publication_dates_preserve_source(raw, expected):
    line = "تاريخ النشر: " + raw
    result = _pdf_publication_date([line])
    assert result["normalized"] == expected
    assert result["source_line"] == line
    assert result["raw"] == raw
    assert result["locator"] == {"page": 1, "line": 1}
    assert result["date_normalization"] == "ARABIC_MONTH_NAME_V1"


@pytest.mark.parametrize("raw", ["٢٩ فبراير ٢٠٢٣", "٣٢ نونبر ٢٠٢٦", "١٣ شهر ٢٠٢٦", "١٣ نونبر ٢٠٢٦ أو ٢٠٢٧"])
def test_invalid_or_ambiguous_arabic_month_dates_remain_unresolved(raw):
    assert _pdf_publication_date(["تاريخ النشر: " + raw])["normalized"] is None


def test_arabic_month_dates_do_not_override_conflicting_publication_dates():
    result = _pdf_publication_date(["تاريخ النشر: ١٣ نونبر ٢٠٢٦\nDate de publication: 14 novembre 2026"])
    assert result["normalized"] is None
    assert result["precision"] == "CONFLICT"


def test_arabic_deadline_is_not_a_publication_date():
    assert _pdf_publication_date(["آخر أجل: ١٣ نونبر ٢٠٢٦"])["normalized"] is None


@pytest.mark.parametrize("raw", ["13/11/2026", "13-11-2026", "١٣/١١/٢٠٢٦", "۱۳/۱۱/۲۰۲۶"])
def test_unambiguous_numeric_day_first_publication_dates(raw):
    line = "تاريخ النشر: " + raw
    result = _pdf_publication_date([line])
    assert result["normalized"] == "2026-11-13"
    assert result["source_line"] == line and result["raw"] == raw
    assert result["date_normalization"] == "UNAMBIGUOUS_DAY_FIRST_V1"


def test_real_pdf_day_first_publication_date_is_extracted():
    value = extract(["Date de publication: 13/11/2026", "The public authority published a detailed oversight report."])
    assert value["published_at"] == "2026-11-13"
    assert value["publication_date"]["locator"] == {"page": 1, "line": 1}
    assert value["publication_date"]["date_normalization"] == "UNAMBIGUOUS_DAY_FIRST_V1"


@pytest.mark.parametrize("raw", ["02/03/2026", "11-12-2026", "31/04/2026", "13/11-2026", "2026/11/13"])
def test_ambiguous_or_invalid_numeric_dates_remain_unresolved(raw):
    assert _pdf_publication_date(["تاريخ النشر: " + raw])["normalized"] is None


def test_consistent_pdf_extraction_preserves_arabic_month_date_in_metadata(monkeypatch):
    class Page:
        # Match the page geometry read by the production extractor.
        mediabox = RectangleObject([0, 0, 595, 842])
        cropbox = mediabox
        rotation = 0

        def extract_text(self, **kwargs):
            return "تاريخ النشر: ١٣ نونبر ٢٠٢٦\nوزارة التربية تعلن فتح التسجيل للخدمة العمومية."
    class Reader:
        is_encrypted = False
        pages = [Page()]
        metadata = {"/Title": "إعلان التسجيل", "/Author": "وزارة التربية"}
        def __init__(self, *args, **kwargs):
            pass
    monkeypatch.setattr("pypdf.PdfReader", Reader)
    value = extract_structured_document(b"%PDF synthetic", content_type="application/pdf", source_url="https://agency.example/notice.pdf")
    assert value["structured_fields"]["pdf_extraction_integrity"]["state"] == "CONSISTENT"
    assert value["published_at"] == "2026-11-13"
    assert value["publication_date"]["source_line"] == "تاريخ النشر: ١٣ نونبر ٢٠٢٦"
    assert value["publication_date"]["date_normalization"] == "ARABIC_MONTH_NAME_V1"


def test_arabic_layout_digit_disagreement_blocks_pdf_evidence(monkeypatch):
    from pypdf import PageObject
    extract = PageObject.extract_text

    def conflicting_layout(page, *args, **kwargs):
        # Font and extractor versions can agree. Inject a layout-only numeric
        # token into this synthetic page so the rejection case is deterministic.
        text = extract(page, *args, **kwargs)
        return text + " 987654" if kwargs.get("extraction_mode") == "layout" else text

    monkeypatch.setattr(PageObject, "extract_text", conflicting_layout)
    font = next((p for p in (Path("C:/Windows/Fonts/arial.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")) if p.exists()), None)
    if not font:
        pytest.skip("no Unicode Arabic fixture font")
    pdfmetrics.registerFont(TTFont("ArabicExtractionFixture", str(font)))
    output = BytesIO()
    document = canvas.Canvas(output)
    document.setFont("ArabicExtractionFixture", 14)
    text = "تاريخ النشر: 2026-11-13"
    document.drawString(40, 750, get_display(arabic_reshaper.reshape(text)))
    document.drawString(40, 710, get_display(arabic_reshaper.reshape("تقرير رسمي يوضح تفاصيل التسجيل في الخدمة العمومية")))
    document.save()
    value = extract_structured_document(output.getvalue(), content_type="application/pdf", source_url="https://agency.example/notice.pdf")
    check = value["structured_fields"]["pdf_extraction_integrity"]
    assert check["state"] == "UNRESOLVED"
    assert check["pages"][0]["state"] == "NUMERIC_EXTRACTION_DISAGREEMENT"
    assert value["published_at"] is None
    action = {"action_type": "FETCH_URL", "provenance_requirements": {}, "event_context": {}}
    assert validate_exact_page(value, action)["reason"] == "PDF_NUMERIC_EXTRACTION_UNRESOLVED"


def test_matching_extractors_with_replacement_glyph_do_not_certify_numeric_integrity(monkeypatch):
    # Both modes can lose the same glyph, so agreement alone is insufficient.
    class Page:
        mediabox = RectangleObject([0, 0, 595, 842])
        cropbox = mediabox
        rotation = 0

        def extract_text(self, **kwargs):
            return "Date de publication: 2 janvier 2099\nMinistry announced benefit amount 12\ufffd3."
    class Reader:
        is_encrypted = False
        pages = [Page()]
        metadata = {"/Title": "Ministry benefit notice", "/Author": "Ministry"}
        def __init__(self, *args, **kwargs):
            pass
    monkeypatch.setattr("pypdf.PdfReader", Reader)
    value = extract_structured_document(b"%PDF synthetic", content_type="application/pdf", source_url="https://agency.example/notice.pdf")
    integrity = value["structured_fields"]["pdf_extraction_integrity"]
    assert integrity["state"] == "UNRESOLVED"
    assert value["published_at"] is None
    action = {"action_type": "FETCH_URL", "provenance_requirements": {}, "event_context": {}}
    assert validate_exact_page(value, action)["reason"] == "PDF_NUMERIC_EXTRACTION_UNRESOLVED"


def test_real_pdf_unknown_glyph_does_not_certify_numeric_integrity():
    font = next((p for p in (Path("C:/Windows/Fonts/arial.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")) if p.exists()), None)
    if not font:
        pytest.skip("no Unicode fixture font")
    pdfmetrics.registerFont(TTFont("UnmappedGlyphFixture", str(font)))
    output = BytesIO()
    document = canvas.Canvas(output)
    document.setFont("UnmappedGlyphFixture", 12)
    document.drawString(40, 750, "Date de publication: 2 janvier 2099")
    document.drawString(40, 720, "Benefit amount 12\ufffd3")
    document.save()
    value = extract_structured_document(output.getvalue(), content_type="application/pdf", source_url="https://agency.example/notice.pdf")
    integrity = value["structured_fields"]["pdf_extraction_integrity"]
    assert integrity["state"] == "UNRESOLVED"
    assert integrity["pages"][0]["state"] in {"TEXT_EXTRACTION_CONTROL_CHARACTER", "TEXT_EXTRACTION_REPLACEMENT_CHARACTER"}
    assert "\x00" in value["text"] or "\ufffd" in value["text"]
    assert value["published_at"] is None
    action = {"action_type": "FETCH_URL", "provenance_requirements": {}, "event_context": {}}
    assert validate_exact_page(value, action)["reason"] == "PDF_NUMERIC_EXTRACTION_UNRESOLVED"


def test_arabic_pdf_presentation_forms_ground_the_original_passage():
    font = next((p for p in (Path("C:/Windows/Fonts/arial.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")) if p.exists()), None)
    if not font:
        pytest.skip("no Unicode Arabic fixture font")
    pdfmetrics.registerFont(TTFont("ArabicClaimFixture", str(font)))
    output = BytesIO()
    document = canvas.Canvas(output)
    document.setFont("ArabicClaimFixture", 14)
    claim = "وزارة التربية تعلن فتح التسجيل للمتقدمين"
    document.drawString(40, 750, get_display(arabic_reshaper.reshape(claim)))
    document.save()
    value = extract_structured_document(output.getvalue(), content_type="application/pdf", source_url="https://agency.example/notice.pdf")
    assert value["structured_fields"]["pdf_extraction_integrity"]["state"] == "CONSISTENT"
    support = resolve_claim_support(value, claim=claim)
    assert support["support_type"] == "DIRECT_SUPPORT"
    assert support["locator"]["page"] == 1
    assert support["passage"] != claim
    assert support["normalization_provenance"] == ["EXACT_DECIMAL_QUANTITY_V1", "UNICODE_NFKC_FOR_COMPARISON"]
