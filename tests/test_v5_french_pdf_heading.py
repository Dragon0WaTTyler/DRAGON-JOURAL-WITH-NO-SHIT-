from dragon.deep_research_executor import classify_document_type
from dragon.institutional_navigation import classify_page_type
from dragon.post_fetch_qualification import qualify_fetched_artifact


def test_french_pdf_heading_classifies_without_inventing_evidence():
    raw = {"url": "https://example.org/document.pdf", "content_type": "application/pdf", "text": "Communiqué du Conseil de la concurrence relatif au projet de concentration économique.", "title": "document.pdf"}
    assert classify_page_type(raw) == "PRESS_RELEASE"
    assert classify_document_type(raw) == "PRESS_RELEASE"
    result = qualify_fetched_artifact(raw, page_type=classify_page_type(raw))
    assert result["state"] == "QUALIFICATION_BLOCKED"
    assert result["first_blocking_reason"] in {"PUBLISHER_UNRESOLVED", "PUBLICATION_DATE_UNRESOLVED"}


def test_pdf_body_mention_does_not_create_press_release_heading():
    raw = {"url": "https://example.org/document.pdf", "content_type": "application/pdf", "text": "Analysis of the market. The communiqué du Conseil was cited in an unrelated discussion.", "title": "document.pdf"}
    assert classify_page_type(raw) != "PRESS_RELEASE"
    assert classify_document_type(raw) != "PRESS_RELEASE"
