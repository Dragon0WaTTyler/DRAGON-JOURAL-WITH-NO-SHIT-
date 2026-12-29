"""Render the real layout: a cover, masthead with lead, then later articles."""

from collections import Counter
import json
import os
from pathlib import Path
import re
import unicodedata

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

from dragon.publication import build_cover_png, build_html, build_pdf_contact_sheet, render_pdf


def _characters(value: str) -> Counter:
    return Counter(char for char in unicodedata.normalize("NFKC", value)
                   if not char.isspace() and unicodedata.category(char) != "Cf")


@pytest.mark.skipif(os.name == "nt", reason="native CSS pagination regression; Windows uses Pillow")
@pytest.mark.parametrize("repetitions,roles", [
    (3, ["LEAD"]),
    (110, ["LEAD"]),
    (5, ["LEAD", "SCIENCE", "NORMAL_NEWS"]),
])
def test_first_article_shares_masthead_and_all_content_survives(tmp_path: Path, repetitions, roles) -> None:
    date = "2099-12-12"
    ordinals = ["الأولى", "الثانية", "الثالثة"]
    articles = [{
        "id": f"fixture-{index}", "status": "ACTIVE", "section": "الواجهة",
        "headline": f"عنوان المادة {ordinals[index - 1]}", "standfirst": "مقدمة عربية للاختبار",
        "byline": "تحرير: DRAGON",
        "body": [f"بداية الفقرة {ordinals[index - 1]} " +
                 "هذه مادة عربية اصطناعية لاختبار استمرار النص عبر الصفحات والأعمدة دون فقد أو تكرار " * repetitions +
                 f" نهاية الفقرة {ordinals[index - 1]}"],
        "source_urls": [f"https://example.org/fixture-{index}"],
    } for index, _role in enumerate(roles, 1)]
    layout = {"pages": [{"article_id": article["id"], "page_role": role}
                         for article, role in zip(articles, roles)]}
    (tmp_path / "articles.json").write_text(json.dumps({"mode": "synthetic", "articles": articles}), encoding="utf-8")
    build_cover_png(tmp_path / "assets/cover.png", date, "عنوان اصطناعي", "مقدمة اصطناعية")
    html = build_html(tmp_path, date, articles, mode="synthetic", layout_plan=layout)
    reader = PdfReader(render_pdf(html, tmp_path / "edition.pdf"))
    texts = [page.extract_text() or "" for page in reader.pages]
    assert not texts[0].strip()  # the canonical cover remains page 1
    second = " ".join(texts[1].split())
    assert "نسخة اختبار اصطناعية" in second
    assert articles[0]["headline"] in second  # original defect leaves only the masthead
    assert "بداية الفقرة الأولى" in second
    if repetitions == 3:
        assert len(texts) == 2
    if repetitions == 110:
        assert len(texts) > 2  # continuation flows naturally
    if len(roles) > 1:
        assert len(texts) == 1 + len(roles)
        for index, article in enumerate(articles, 1):
            assert article["headline"] in " ".join(texts[index].split())
    for text in texts[1:]:
        assert "مادة عربية اصطناعية" in " ".join(text.split())
    # Count all reader characters, not just a headline or ending sentinel.
    # Glyph extraction can reorder mixed bidi runs, so whitespace/order is not
    # used as a fidelity oracle. Compare the full inventory with multiplicity.
    expected = "DRAGONنسخة اختبار اصطناعية" + date
    for article in articles:
        expected += "".join(article[key] for key in ("section", "headline", "standfirst", "byline"))
        expected += "".join(article["body"]) + "المصادر" + "".join(article["source_urls"])
    actual = "".join(texts[1:])
    assert not (_characters(expected) - _characters(actual))
    assert not (_characters(actual) - _characters(expected) - Counter({"•": len(articles)}))
    # Each article starts exactly once; paragraphs retain both boundaries.
    for index in range(1, len(articles) + 1):
        assert len(re.findall(f"بداية الفقرة {ordinals[index - 1]}", " ".join(actual.split()))) == 1
        assert len(re.findall(f"نهاية الفقرة {ordinals[index - 1]}", " ".join(actual.split()))) == 1


def test_contact_sheet_renders_painted_pages_not_unused_cover_resource(tmp_path: Path) -> None:
    from PIL import Image
    from reportlab.pdfgen.canvas import Canvas

    black = tmp_path / "black.png"
    Image.new("RGB", (100, 100), "black").save(black)
    raw = tmp_path / "raw.pdf"
    canvas = Canvas(str(raw), pagesize=(595, 842))
    canvas.drawImage(str(black), 0, 0, width=595, height=842)
    canvas.showPage()
    canvas.setFillColorRGB(1, 0, 0)
    canvas.rect(0, 0, 595, 842, fill=1, stroke=0)
    canvas.showPage()
    canvas.save()
    reader = PdfReader(raw)
    # Reproduce native PDF shared resources: page 2 declares the black cover,
    # but its content stream paints only a red rectangle.
    reader.pages[1]["/Resources"][NameObject("/XObject")] = reader.pages[0]["/Resources"]["/XObject"]
    assert len(reader.pages[1].images) == 1
    writer = PdfWriter()
    writer.append_pages_from_reader(reader)
    pdf = tmp_path / "shared-resource.pdf"
    with pdf.open("wb") as stream:
        writer.write(stream)
    contact = build_pdf_contact_sheet(pdf, tmp_path / "contact.png")
    with Image.open(contact) as sheet:
        assert sheet.getpixel((18 + 103, 18 + 146)) == (0, 0, 0)
        assert sheet.getpixel((18 + 207 + 18 + 103, 18 + 146)) == (255, 0, 0)
