"""Offline geometry regressions; generated PDFs are explicitly synthetic."""
from io import BytesIO
from pathlib import Path
import subprocess

import pytest
from reportlab.pdfgen.canvas import Canvas

from dragon.structured_extraction import (
    _displaced_folio_correction, _folio_witnesses, extract_structured_document,
)


def synthetic_pdf(*, pages=3, duplicates=False, transformed=False):
    output = BytesIO()
    doc = Canvas(output)
    for index in range(pages):
        doc.drawString(70, 800, "Institutional running header 2027")
        doc.setFont("Helvetica", 10)
        doc.saveState()
        if transformed:
            doc.translate(1, 0)
        doc.drawString(70 if index % 2 == 0 else 520, 25, str(100 + index))
        if duplicates:
            doc.drawString(90, 30, str(100 + index))
        doc.restoreState()
        doc.drawString(70, 700, "The programme reports spending of 21 MAD.")
        doc.showPage()
    doc.save()
    return output.getvalue()


def extract(payload):
    return extract_structured_document(payload, content_type="application/pdf",
                                       source_url="https://example.org/offline.pdf")


def test_sequential_edge_folio_after_header_is_compared_without_text_rewrite():
    value = extract(synthetic_pdf())
    integrity = value["structured_fields"]["pdf_extraction_integrity"]
    assert integrity["state"] == "CONSISTENT"
    for page, check in zip(value["structured_fields"]["pdf_pages"], integrity["pages"]):
        correction = check["ordering_correction"]
        assert correction["method"] == "GEOMETRIC_SEQUENTIAL_FOLIO_DISPLACEMENT"
        assert correction["witness_pages"] == [1, 2, 3]
        assert correction["body_ordered_lines_equal"] and correction["numeric_tokens_equal"]
        assert check["plain_digits"] != check["layout_digits"]
        assert page["text"].index(correction["footer"]) < page["text"].index("The programme")


@pytest.mark.parametrize("options", [{"pages": 1}, {"pages": 2}, {"duplicates": True}, {"transformed": True}])
def test_unwitnessed_duplicate_or_transformed_footer_stays_unresolved(options):
    value = extract(synthetic_pdf(**options))
    assert value["structured_fields"]["pdf_extraction_integrity"]["state"] == "UNRESOLVED"
    assert all(p["ordering_correction"] is None for p in value["structured_fields"]["pdf_extraction_integrity"]["pages"])


def test_folio_sequence_cannot_be_invented_from_unrelated_or_missing_labels():
    def candidate(text):
        return {"text": text, "y_fraction": .04, "font_fraction": .013}
    assert not _folio_witnesses([candidate("7"), candidate("9"), candidate("8")])
    assert not _folio_witnesses([candidate("7"), None, candidate("9")])
    assert _folio_witnesses([candidate("7"), candidate("8"), candidate("9")])


@pytest.mark.parametrize("plain_body,layout_body", [
    ("A 10 MAD B 20 MAD", "A 20 MAD B 10 MAD"),  # Same digit bag, changed association.
    ("A 1 2 MAD", "A 12 MAD"),  # Same ordered characters, corrupted numeric boundary.
    ("A 1 -2 MAD", "A 1-2 MAD"),  # Sign boundary must not change silently.
    ("A . 5 MAD", "A .5 MAD"),  # Leading decimal separator boundary.
    ("A 10 MAD\nB 20 MAD", "A 10 MAD B 20 MAD"),  # Lost row association.
    ("A 10 MAD\nB 20 MAD", "A 10 MAD\nB 20 MAD\nB 20 MAD"),  # Duplicate body.
    ("A 10 MAD\nB 20 MAD", "A 10 MAD"),  # Missing body.
    ("Year 2025 2026\nA 10 20", "Year 2025     2026\nA 10     20"),  # Numeric columns excluded.
    ("Chart 10 20 30", "Chart 30 10 20"),
])
def test_footer_does_not_resolve_corruption_tables_charts_or_missing_content(plain_body, layout_body):
    assert _displaced_folio_correction("Header\n7\n" + plain_body,
        "Header\n" + layout_body + "\n7", {"text": "7"}, [1, 2, 3]) is None


@pytest.mark.parametrize("bad,state", [("\ufffd", "TEXT_EXTRACTION_REPLACEMENT_CHARACTER"),
                                      ("\x01", "TEXT_EXTRACTION_CONTROL_CHARACTER")])
def test_matching_bad_glyphs_cannot_be_overridden_by_folio_correction(monkeypatch, bad, state):
    from pypdf.generic import RectangleObject
    class Page:
        mediabox = cropbox = RectangleObject([0, 0, 600, 840])
        rotation = 0
        def __init__(self, label): self.label = str(label)
        def extract_text(self, **kwargs):
            if kwargs.get("visitor_text"):
                kwargs["visitor_text"](self.label, [1,0,0,1,0,0], [1,0,0,1,60,25], None, 10)
            text = "Header\nAmount 12" + bad + "3"
            return text + "\n" + self.label if kwargs.get("extraction_mode") else "Header\n" + self.label + "\nAmount 12" + bad + "3"
    class Reader:
        is_encrypted = False
        metadata = {}
        pages = [Page(7), Page(8), Page(9)]
        def __init__(self, *args, **kwargs): pass
    monkeypatch.setattr("pypdf.PdfReader", Reader)
    checks = extract(b"synthetic mocked reader")["structured_fields"]["pdf_extraction_integrity"]["pages"]
    assert all(p["state"] == state and p["ordering_correction"] is None for p in checks)


def test_genuine_cst_safe_footers_do_not_resolve_ambiguous_tables():
    path = Path("docs/evidence/interactive-tgr-october-2026-2026-12-11/capsules/91a0f5d24a524159b6f8fbeff7e02739.body")
    if not path.exists(): pytest.skip("Preserved genuine CST PDF required")
    value = extract(path.read_bytes())
    integrity = value["structured_fields"]["pdf_extraction_integrity"]
    assert integrity["state"] == "UNRESOLVED"
    by_page = {p["page"]: p for p in integrity["pages"]}
    assert by_page[99]["ordering_correction"]["method"] == "GEOMETRIC_SEQUENTIAL_FOLIO_DISPLACEMENT"
    assert by_page[82]["ordering_correction"]["method"] == "GEOMETRIC_SEQUENTIAL_FOLIO_DISPLACEMENT"
    assert all(by_page[p]["state"] != "CONSISTENT" for p in (28, 29, 42, 68, 74, 75, 76))
    assert value["published_at"] is None


def test_genuine_ministry_total_charge_token_and_document_stay_unresolved():
    common = Path(subprocess.check_output(["git", "rev-parse", "--git-common-dir"], text=True).strip()).resolve()
    path = common / "dragon-segma-ministry-diagnostic/capsules-network/41ed34a8a9774fbe9dbde14ffe6d26e4.body"
    if not path.exists(): pytest.skip("Preserved genuine Ministry PDF required")
    value = extract(path.read_bytes())
    integrity = value["structured_fields"]["pdf_extraction_integrity"]
    assert integrity["state"] == "UNRESOLVED"
    charge_page = integrity["pages"][67]
    assert charge_page["state"] != "CONSISTENT" and charge_page["ordering_correction"] is None
    assert "5.894.985   .527,61" in charge_page["layout_text"]
    assert value["published_at"] is None
