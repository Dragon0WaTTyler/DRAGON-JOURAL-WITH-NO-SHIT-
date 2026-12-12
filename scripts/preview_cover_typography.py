#!/usr/bin/env python3
"""Isolated synthetic typography evidence; no orchestrator or provider calls.

Run with tools/cloud-venv/bin/python scripts/preview_cover_typography.py OUTPUT.
OUTPUT must be a new directory. This is never a publication acceptance gate.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unicodedata
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageFont
from pypdf import PdfReader
from dragon.design import build_cover_brief, build_layout_plan, validate_cover_brief
from dragon.epubcheck import run_epubcheck
from dragon.publication import (
    _font, build_cover_png, build_epub, build_hero_art_png, build_html, build_pdf_contact_sheet,
    render_pdf, validate_epub, validate_pdf,
    validate_publication_source,
)
from dragon.state import sha256_file


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def raster_readback(pdf: Path, output: Path) -> None:
    """Inspect painted PDF pages, rather than possibly unused image resources."""
    subprocess.run(["pdftoppm", "-scale-to", "1169", "-png", str(pdf), str(output / "pdf-page")],
                   check=True, capture_output=True, timeout=60)
    pages = sorted(output.glob("pdf-page-*.png"))
    build_pdf_contact_sheet(pdf, output / "pdf-contact-sheet.png", columns=min(4, len(pages)))


def inspect_preview_content(pdf: Path, epub: Path, articles: list[dict], date: str) -> dict:
    """Preview evidence only: no publication policy or production gate changes."""
    def characters(value: str) -> Counter:
        return Counter(char for char in unicodedata.normalize("NFKC", value)
                       if not char.isspace() and unicodedata.category(char) != "Cf")

    texts = [page.extract_text() or "" for page in PdfReader(pdf).pages]
    header = characters("DRAGONنسخة اختبار اصطناعية" + date)
    empty_pages = [index for index, text in enumerate(texts[1:], 2) if not characters(text)]
    header_only = [index for index, text in enumerate(texts[1:], 2)
                   if characters(text) and not (characters(text) - header)]
    expected = "".join(
        "".join(article[key] for key in ("section", "headline", "standfirst", "byline")) +
        "".join(article["body"]) + "المصادر" + "".join(article["source_urls"])
        for article in articles
    )
    # Extractors can reorder mixed bidi runs. Inventory with multiplicity checks
    # completeness; actual page rasters remain necessary for visual/order QA.
    missing = characters(expected) - characters("".join(texts[1:]))
    ns = {"h": "http://www.w3.org/1999/xhtml"}
    with ZipFile(epub) as archive:
        root = ElementTree.fromstring(archive.read("OEBPS/edition.xhtml"))
    nodes = {node.get("id"): node for node in root.findall(".//h:article", ns)}
    paragraph_mismatches = []
    for article in articles:
        node = nodes.get(article["id"])
        if (node is None or node.findtext("h:h2", namespaces=ns) != article["headline"] or
            [element.text for element in node.findall("h:p", ns)] !=
                [article["section"], article["standfirst"], article["byline"], *article["body"]]):
            paragraph_mismatches.append(article["id"])
    return {
        "status": "FAIL" if empty_pages or header_only or missing or paragraph_mismatches else "PASS",
        "pdf_pages": len(texts), "blank_content_pages": empty_pages,
        "header_only_content_pages": header_only,
        "pdf_missing_reader_characters": dict(missing),
        "epub_exact_paragraph_mismatches": paragraph_mismatches,
        "epub_article_ids": list(nodes),
        "pdf_completeness_method": "Unicode character inventory with multiplicity; bidi order checked visually",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output.resolve()
    # Refuse to overwrite any existing edition, fixture, or review evidence.
    output.mkdir(parents=True, exist_ok=False)
    date = "2099-12-12"
    lead = {
        "id": "synthetic-typography", "section_id": "front", "section": "الواجهة",
        "status": "ACTIVE", "story_key": "synthetic-cover-typography",
        "headline": "العربية تقرأ بوضوح\nهل يعمل DRAGON؟",
        "standfirst": "عَرَبِيَّة سليمة: «المعطيات اصطناعية»، والتدقيق مستمر؛ هذه نسخة اختبار للقراءة واتجاه النص، وليست أخبارا حقيقية أو مادة معدة للنشر.",
        "byline": "تحرير: DRAGON",
        "body": [
            "هذه مادة عربية اصطناعية لا تتضمن أخبارا أو ادعاءات واقعية. نختبر وصل الحروف واتجاه القراءة وعلامات الترقيم، مع الحفاظ على النص الأصلي. " * 6,
            "هل يعمل DRAGON (v1.1.0)؟ نعم، هذا اختبار محلي فقط. النتيجة (بعد التدقيق): 12.5% خلال 2026، مقارنة بـ9.8% في 2025. «لا تكفي المطابقة لإثبات السببية.» " * 4,
        ],
        # A synthetic citation for link preservation only; never fetched.
        "source_urls": ["https://example.org/synthetic-fixture"],
    }
    secondary = [{"id": f"synthetic-teaser-{index}", "section_id": "culture", "headline": text}
                 for index, text in enumerate([
                     "قال المصدر: «اختبار»، فما المؤكد؟",
                     "النتيجة (بعد التدقيق): 12.5%",
                     "هل يعمل DRAGON (v1.1.0)؟",
                     "عَرَبِيَّة سليمة، واتجاه واضح",
                     "أرقام الاختبار: 2026؛ لا أخبار",
                 ])]
    brief = build_cover_brief(date, lead, secondary, synthetic=True, metadata={
        "issue": "عدد تجريبي 12", "price": "0 درهم", "website": "dragon.example",
        "qr_target": "https://example.org/synthetic-fixture",
    })
    brief_issues = validate_cover_brief(brief, {lead["id"], *[item["id"] for item in secondary]}, expected_date=date)
    assert not brief_issues, brief_issues
    assert brief["hero_art"]["provider_mode"] == "NONE"
    write_json(output / "cover-direction.json", brief)
    write_json(output / "articles.json", {"mode": "synthetic", "articles": [lead]})
    layout = build_layout_plan([lead], brief)
    write_json(output / "layout-plan.json", layout)
    hero = build_hero_art_png(output / "assets/hero-art.png", date,
                              brief["visual"]["hero_mode"], brief["visual"]["archetype"])
    cover = build_cover_png(output / "assets/cover.png", date, lead["headline"], lead["standfirst"],
                             mode="synthetic", cover_brief=brief, hero_art_path=hero)
    thumb = output / "cover-thumbnail.png"
    with Image.open(cover) as image:
        image.resize((248, 351), Image.Resampling.LANCZOS).save(thumb)
    html = build_html(output, date, [lead], mode="synthetic", layout_plan=layout)
    source_issues = validate_publication_source(html.read_text(encoding="utf-8"), [lead], layout)
    pdf = render_pdf(html, output / "synthetic-preview.pdf")
    pdf_report = validate_pdf(pdf, canonical_cover=cover, expected_source_urls=tuple(lead["source_urls"]))
    epub = build_epub(output / "synthetic-preview.epub", date, [lead], cover, mode="synthetic")
    epub_report = validate_epub(epub, canonical_cover=cover, expected_article_ids=(lead["id"],))
    epubcheck = run_epubcheck(ROOT, epub, output / "epubcheck-raw.json")
    content_report = inspect_preview_content(pdf, epub, [lead], date)
    raster_readback(pdf, output)
    with ZipFile(epub) as archive:
        epub_cover = archive.read("OEBPS/cover.png")
        # Read back the actual EPUB content for offline browser inspection.
        for name in archive.namelist():
            if name.startswith("OEBPS/"):
                path = output / "epub-readback" / name.removeprefix("OEBPS/")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(name))
    cover_hash = sha256_file(cover)
    report = {
        "scope": "ISOLATED_SYNTHETIC_PREVIEW_ONLY", "production_status": "PRODUCTION_BLOCKED",
        "production_owner": "Windows", "provider_mode": "NONE",
        "font": str(_font(20).path),
        "font_layout": ImageFont.Layout(_font(20).layout_engine).name,
        "skill": brief["skill"], "brief_hash": brief["brief_hash"],
        "cover_sha256": cover_hash, "hero_sha256": sha256_file(hero),
        "thumbnail_source_sha256": cover_hash,
        "html_cover_sha256": sha256_file(html.parent / "assets/cover.png"),
        "html_source_issues": source_issues,
        "epub_cover_sha256": hashlib.sha256(epub_cover).hexdigest(),
        "pdf": pdf_report, "epub": epub_report, "epubcheck": epubcheck,
        "content_readback": content_report,
        "artifacts": {str(path.relative_to(output)): sha256_file(path)
                      for path in [cover, hero, thumb, html, pdf, epub]},
    }
    write_json(output / "validation.json", report)
    assert not source_issues, source_issues
    assert report["epub_cover_sha256"] == report["html_cover_sha256"] == cover_hash
    for result in (pdf_report, epub_report, epubcheck, content_report):
        assert result["status"] == "PASS", result
    print(json.dumps({"status": "PASS", "output": str(output), "cover_sha256": cover_hash,
                      "pdf_cover_visual_rms": pdf_report["cover_visual_rms"], "epubcheck": epubcheck}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
