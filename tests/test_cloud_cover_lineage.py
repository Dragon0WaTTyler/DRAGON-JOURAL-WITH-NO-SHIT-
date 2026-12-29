"""A bounded, offline cross-format check using the existing native PDF backend."""

import json
import os
from pathlib import Path
from zipfile import ZipFile

from dragon.design import build_cover_brief, build_layout_plan, validate_cover_brief
from dragon.epubcheck import run_epubcheck
from dragon.publication import (
    build_cover_png, build_epub, build_hero_art_png, build_html, render_pdf,
    validate_epub, validate_pdf, validate_publication_source,
)
from dragon.state import sha256_file


def test_one_skill_brief_and_canonical_cover_feed_all_formats(tmp_path: Path) -> None:
    date = "2099-12-12"
    article = {
        "id": "cloud-fixture", "section_id": "front", "section": "الواجهة",
        "status": "ACTIVE", "story_key": "synthetic-cloud-cover",
        "headline": "اختبار الغلاف العربي الموحد",
        "standfirst": "مادة اصطناعية لفحص الغلاف واتجاه القراءة لا تمثل أخبارا حقيقية.",
        "byline": "تحرير: DRAGON",
        "body": ["هذا نص عربي اصطناعي يختبر سلامة القراءة والتنسيق ولا يقدم أي خبر أو ادعاء واقعي. " * 12],
        "source_urls": ["https://example.org/synthetic-fixture"],
    }
    brief = build_cover_brief(date, article, [], synthetic=True)
    assert validate_cover_brief(brief, {article["id"]}, expected_date=date) == []
    assert brief["hero_art"]["provider_mode"] == "NONE"
    hero = build_hero_art_png(
        tmp_path / "assets" / "hero.png", date,
        brief["visual"]["hero_mode"], brief["visual"]["archetype"],
    )
    cover = build_cover_png(
        tmp_path / "assets" / "cover.png", date,
        article["headline"], article["standfirst"], mode="synthetic",
        hero_art_path=hero, cover_brief=brief,
    )
    canonical_hash = sha256_file(cover)
    (tmp_path / "articles.json").write_text(
        json.dumps({"mode": "synthetic", "articles": [article]}, ensure_ascii=False),
        encoding="utf-8",
    )
    layout = build_layout_plan([article], brief)
    html = build_html(tmp_path, date, [article], mode="synthetic", layout_plan=layout)
    assert validate_publication_source(html.read_text(encoding="utf-8"), [article], layout) == []
    pdf = render_pdf(html, tmp_path / "fixture.pdf")
    pdf_report = validate_pdf(pdf, canonical_cover=cover, expected_source_urls=tuple(article["source_urls"]))
    epub = build_epub(tmp_path / "fixture.epub", date, [article], cover, mode="synthetic")
    epub_report = validate_epub(epub, canonical_cover=cover, expected_article_ids=(article["id"],))
    with ZipFile(epub) as archive:
        assert archive.read("OEBPS/cover.png") == cover.read_bytes()
    assert sha256_file(cover) == canonical_hash
    assert epub_report["status"] == "PASS", epub_report
    # Explicit opt-in exercises the real, pinned distribution. Default safe
    # regressions continue to work in CI without downloading Java tooling.
    if os.environ.get("DRAGON_CLOUD_EPUBCHECK") == "1":
        root = Path(__file__).resolve().parents[1]
        epubcheck_report = run_epubcheck(root, epub, tmp_path / "epubcheck-raw.json")
        (tmp_path / "epubcheck.json").write_text(
            json.dumps(epubcheck_report, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        assert epubcheck_report["status"] == "PASS", epubcheck_report
    assert pdf_report["canonical_cover_sha256"] == canonical_hash
    assert pdf_report["status"] == "PASS", pdf_report
