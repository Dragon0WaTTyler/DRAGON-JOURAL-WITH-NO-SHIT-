"""Native page typing must separate fetched article bodies from navigation."""

from dragon.institutional_navigation import classify_page_type


def _raw(*, text, headline="A specific article headline", h1=None, jsonld_type="NewsArticle", links=None, published=True):
    return {
        "url": "https://publisher.example/a-specific-article.html",
        "canonical_url": "https://publisher.example/a-specific-article.html",
        "title": headline,
        "text": text,
        "published_at": "2026-12-11T10:30:46+00:00" if published else None,
        "links": links or [],
        "article_metadata": {
            "title": headline,
            "jsonld_article_types": [jsonld_type] if jsonld_type else [],
            "signals": {"h1": h1 if h1 is not None else headline, "jsonld_headline": headline},
        },
        "content_type": "text/html",
    }


def _paragraphs(count=5):
    return "\n".join(
        f"Paragraph {index} describes a concrete event, who said it, and what happened with enough detail for a reader."
        for index in range(count)
    )


def test_article_metadata_plus_matching_visible_identity_and_substantive_body_escapes_discovery_label():
    raw = _raw(text=_paragraphs(17))
    assert classify_page_type(raw, action={"discovery_only": True}) == "ARTICLE_DETAIL"


def test_misleading_jsonld_article_type_does_not_turn_listing_into_article():
    raw = _raw(text="\n".join(["Recent articles", *(f"Headline {i}" for i in range(30))]), links=["/a", "/b"])
    assert classify_page_type(raw, action={"discovery_only": True}) == "LISTING_PAGE"


def test_short_genuine_press_announcement_keeps_its_document_type():
    raw = _raw(text="Press release: the municipality announced that the public service will reopen tomorrow.", jsonld_type=None, links=["/contact"])
    assert classify_page_type(raw, action={"discovery_only": True}) == "PRESS_RELEASE"


def test_long_navigation_text_is_not_article_without_matching_body_identity():
    raw = _raw(text=_paragraphs(17), h1="Latest news and announcements", links=[f"/story/{i}" for i in range(20)])
    assert classify_page_type(raw, action={"discovery_only": True}) == "LISTING_PAGE"


def test_incomplete_article_extraction_does_not_pass_on_metadata_alone():
    raw = _raw(text="A headline and a short teaser.")
    assert classify_page_type(raw) == "UNKNOWN_PAGE_TYPE"


def test_conflicting_document_identity_fails_closed_despite_long_body_and_article_metadata():
    raw = _raw(text=_paragraphs(17), h1="A different page identity")
    assert classify_page_type(raw) == "UNKNOWN_PAGE_TYPE"

    conflicting_metadata = _raw(text=_paragraphs(17))
    conflicting_metadata["article_metadata"]["title"] = "A different metadata headline"
    assert classify_page_type(conflicting_metadata) == "UNKNOWN_PAGE_TYPE"


def test_publication_detail_path_is_not_mistaken_for_publications_index():
    raw = _raw(text="The report presents the findings of the annual audit and its recommendations.", jsonld_type=None)
    raw["url"] = raw["canonical_url"] = "https://agency.example/reports/annual-audit-2026"
    raw["title"] = "Annual audit report"
    assert classify_page_type(raw) == "REPORT_DETAIL"


def test_headlines_index_category_and_sitemap_remain_navigation():
    headlines = _raw(text="Latest headlines", jsonld_type=None, links=["/news/one", "/news/two"], published=False)
    headlines["url"] = headlines["canonical_url"] = "https://publisher.example/news"
    assert classify_page_type(headlines) == "NEWS_INDEX"

    category = _raw(text="Transport news and updates", jsonld_type=None, links=["/news/one"])
    category["url"] = category["canonical_url"] = "https://publisher.example/category/transport"
    assert classify_page_type(category) == "CATEGORY_PAGE"

    sitemap = _raw(text="/news/one /news/two", jsonld_type=None, links=["/news/one", "/news/two"])
    sitemap["url"] = sitemap["canonical_url"] = "https://publisher.example/sitemap.xml"
    assert classify_page_type(sitemap) == "OTHER_NAVIGATION"
