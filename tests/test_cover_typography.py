"""Raster regressions for the original double-bidi canonical cover defect."""

import json
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont, features

from dragon import publication
from dragon.design import build_cover_brief


FIXTURES = json.loads((Path(__file__).resolve().parents[1] /
                      "design/fixtures/arabic-publication.json").read_text(encoding="utf-8"))
SAMPLES = [
    ("اختبار الغلاف العربي الموحد", "اختبار الغلاف العربي الموحد"),
    ("عَرَبِيَّة: لا، لِمَ؟", "عَرَبِيَّة: لا، لِمَ؟"),
    ("DRAGON (v1.1.0): هل يعمل؟", "\u2066DRAGON\u2069 (\u2066v1.1.0\u2069): هل يعمل؟"),
    *[(FIXTURES[key], FIXTURES[key]) for key in ("punctuation", "parentheses", "quotation")],
    (FIXTURES["mixed_company"], FIXTURES["mixed_company"].replace("OpenAI", "\u2066OpenAI\u2069")),
    ("النتيجة: 12.5%، بتاريخ 2099-12-12.", "النتيجة: \u206612.5%\u2069، بتاريخ \u20662099-12-12\u2069."),
    (FIXTURES["mixed_url"], FIXTURES["mixed_url"].replace(
        "https://example.org/report?id=7", "\u2066https://example.org/report?id=7\u2069")),
    (FIXTURES["mixed_doi"], FIXTURES["mixed_doi"].replace(
        "10.1000/example.2026.7", "\u206610.1000/example.2026.7\u2069")),
]


@pytest.mark.skipif(not features.check_feature("raqm"), reason="requires native RAQM layout")
@pytest.mark.parametrize("text,reference_text", SAMPLES)
def test_rtl_raster_matches_single_native_layout(text: str, reference_text: str) -> None:
    """Compare painted pixels, not just PNG validity or shared cover hashes."""
    font = ImageFont.truetype(publication._font_path(), 30, layout_engine=ImageFont.Layout.RAQM)
    actual = Image.new("RGB", (1600, 90), "white")
    expected = actual.copy()
    publication._draw_rtl_lines(ImageDraw.Draw(actual), (1580, 10), [text], font,
                                fill="black", spacing=40)
    reference = ImageDraw.Draw(expected)
    reference.text((1580, 10), reference_text, font=font, fill="black", anchor="ra",
                   direction="rtl", language="ar")
    assert ImageChops.difference(actual, expected).getbbox() is None
    assert publication._rtl_textlength(reference, text, font) == reference.textlength(
        reference_text, font=font, direction="rtl", language="ar",
    )


@pytest.mark.parametrize("engine", [ImageFont.Layout.BASIC, ImageFont.Layout.RAQM])
def test_layout_engine_contract_and_wrapping(engine) -> None:
    if engine == ImageFont.Layout.RAQM and not features.check_feature("raqm"):
        pytest.skip("requires native RAQM layout")
    font = ImageFont.truetype(publication._font_path(), 30, layout_engine=engine)
    text = "DRAGON: اختبار الغلاف العربي (2026)، هل يعمل؟"
    value, options = publication._rtl_layout(text, font)
    if engine == ImageFont.Layout.RAQM:
        assert value == "\u2066DRAGON\u2069: اختبار الغلاف العربي (\u20662026\u2069)، هل يعمل؟"
        assert options == {"direction": "rtl", "language": "ar"}
    else:
        import arabic_reshaper
        from bidi import get_display

        assert options == {}
        reference = "\u2066DRAGON\u2069: اختبار الغلاف العربي (\u20662026\u2069)، هل يعمل؟"
        assert value == get_display(arabic_reshaper.reshape(reference), base_dir="R").replace("\u2066", "").replace("\u2069", "")
        assert "DRAGON" in value and "2026" in value and "؟" in value
        marked = publication._visual_arabic("عَرَبِيَّة")
        assert all(mark in marked for mark in ("َ", "ِ", "ّ"))
    draw = ImageDraw.Draw(Image.new("RGB", (500, 300)))
    lines = publication._rtl_lines(draw, text, font, 240)
    assert " ".join(lines) == text
    assert all(publication._rtl_textlength(draw, line, font) <= 240 for line in lines)
    raster = Image.new("RGB", (800, 90), "white")
    reference_raster = raster.copy()
    publication._draw_rtl_lines(ImageDraw.Draw(raster), (780, 10), [text], font,
                                fill="black", spacing=40)
    ImageDraw.Draw(reference_raster).text((780, 10), value, font=font, fill="black",
                                         anchor="ra", **options)
    assert ImageChops.difference(raster, reference_raster).getbbox() is None


def test_fit_rejects_overwide_single_token() -> None:
    draw = ImageDraw.Draw(Image.new("RGB", (500, 300)))
    with pytest.raises(ValueError, match="cannot fit without clipping"):
        publication._fit_rtl_lines(draw, "DRAGON" * 50, width=100, maximum_lines=1,
                                   maximum_font_size=20, minimum_font_size=13)


@pytest.mark.parametrize("archetype", ["B", "C", "A"])
def test_all_cover_copy_uses_single_layout_and_preserves_text_zones(tmp_path, monkeypatch, archetype) -> None:
    """The canonical builder must use the correct path for every text field."""
    if not features.check_feature("raqm"):
        pytest.skip("requires native RAQM layout")
    article = {
        "id": "fixture", "section_id": "front", "cover_archetype": archetype,
        "headline": "العربية بوضوح\nهل يعمل DRAGON؟",
        "standfirst": "عَرَبِيَّة: «اختبار اصطناعي»، لا يمثل أخبارا؛ فهل تقرأ بوضوح؟",
    }
    brief = build_cover_brief("2099-12-12", article, [], synthetic=True,
                              metadata={"issue": "عدد 12", "price": "0 درهم", "website": "DRAGON.example"})
    # Exercise an Arabic masthead without changing the configured DRAGON brand.
    brief["masthead"] = "دراغون"
    brief["supporting"] = {
        "top_teasers": [{"headline": "OpenAI: ماذا تغيّر؟"}],
        "bottom_teasers": [{"headline": "النتيجة (بعد التدقيق)؛ 12.5%"}],
    }
    calls = []
    original = ImageDraw.ImageDraw.text

    def record(draw, xy, text, *args, **kwargs):
        assert kwargs.get("direction") == "rtl"
        assert kwargs.get("language") == "ar"
        box = draw.textbbox(xy, text, font=kwargs["font"], anchor=kwargs["anchor"],
                            direction="rtl", language="ar")
        reference = Image.new("RGB", (827, 1169), "#0B0B0B" if archetype == "A" else "#F2F1EC")
        original(ImageDraw.Draw(reference), xy, text, *args, **kwargs)
        calls.append((text, box, reference.crop(box)))
        return original(draw, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    hero = publication.build_hero_art_png(tmp_path / "hero.png", "2099-12-12",
                                          brief["visual"]["hero_mode"], archetype)
    cover = publication.build_cover_png(tmp_path / "cover.png", "2099-12-12", article["headline"],
                                        article["standfirst"], mode="synthetic",
                                        cover_brief=brief, hero_art_path=hero)
    painted = [text.replace("\u2066", "").replace("\u2069", "") for text, box, crop in calls]
    for value in [brief["masthead"], brief["issue_label"], *brief["typography"]["headline_lines"],
                  "OpenAI: ماذا تغيّر؟", "النتيجة (بعد التدقيق)؛ 12.5%", article["standfirst"],
                  "غير مخصصة للنشر أو التوزيع"]:
        assert value in painted
    assert any("عدد 12" in text and "DRAGON.example" in text for text in painted)
    with Image.open(cover) as image:
        for text, (left, top, right, bottom), crop in calls:
            assert 34 <= left < right <= 793
            assert 34 <= top < bottom <= 1135
            # Pasting hero art later must not erase any headline pixels.
            if text.replace("\u2066", "").replace("\u2069", "") in brief["typography"]["headline_lines"]:
                assert ImageChops.difference(image.crop((left, top, right, bottom)), crop).getbbox() is None
