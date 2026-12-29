"""Offline byte preservation and replay checks for a future pilot boundary."""

import hashlib
from io import BytesIO
import socket

import pytest

from dragon.pilot_evidence import PilotEvidenceError, PilotEvidenceStore
from dragon.structured_extraction import extract_structured_document
from reportlab.pdfgen import canvas


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("pilot evidence storage attempted a network request")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)


def capture(store, *, body=b"%PDF-original\x00\xff", status=200, encoding="identity"):
    return store.capture(body=body, requested_url="https://example.org/index", final_url="https://example.org/report.pdf",
        redirects=[{"status": 302, "from": "https://example.org/index", "to": "https://example.org/report.pdf"}],
        retrieved_at="2099-01-02T12:00:00+00:00", content_type="application/pdf", status=status, content_encoding=encoding)


def test_original_response_and_located_extraction_survive_reopen(tmp_path):
    root = tmp_path / "capsule"
    store = PilotEvidenceStore(root)
    ref = capture(store)
    receipt, body = store.verify_capture(ref)
    assert body == b"%PDF-original\x00\xff"
    assert receipt["body_sha256"] == hashlib.sha256(body).hexdigest()
    assert receipt["transport_decoding"] == "HTTP_TRANSFER_FRAMING_REMOVED_NO_CONTENT_DECODING"
    text = "first page\n\nنتيجة ١٢٣"
    bound = store.bind_extraction(ref, text=text, passages=[{"text": "نتيجة ١٢٣", "locator": {"page": 2, "line": 1}}],
                                  pages=[{"page": 1, "text": "first page"}, {"page": 2, "text": "نتيجة ١٢٣"}])
    metadata = PilotEvidenceStore.open(root).verify_extraction(bound)
    assert metadata["body_sha256"] == receipt["body_sha256"]
    assert metadata["extracted_text_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert metadata["extracted_text_sha256"] != receipt["body_sha256"]
    assert metadata["passages"][0]["locator"]["page"] == 2


@pytest.mark.parametrize("target", ["body", "response.json", "text.utf8", "extraction.json"])
def test_modified_or_missing_artifacts_block_replay(tmp_path, target):
    store = PilotEvidenceStore(tmp_path / "capsule")
    ref = capture(store)
    bound = store.bind_extraction(ref, text="first page", passages=[{"text": "first page", "locator": {"page": 1}}],
                                  pages=[{"page": 1, "text": "first page"}])
    path = store.root / (ref["artifact_id"] + "." + target)
    path.write_bytes(b"tampered")
    with pytest.raises(PilotEvidenceError):
        store.verify_extraction(bound)
    path.unlink()
    with pytest.raises(PilotEvidenceError):
        store.verify_extraction(bound)


def test_page_mismatch_and_nonqualifying_response_are_rejected(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsule")
    ref = capture(store)
    with pytest.raises(PilotEvidenceError, match="PASSAGE_PAGE_MISMATCH"):
        store.bind_extraction(ref, text="first\nsecond", passages=[{"text": "first", "locator": {"page": 2}}],
                              pages=[{"page": 1, "text": "first"}, {"page": 2, "text": "second"}])
    with pytest.raises(PilotEvidenceError, match="PASSAGE_LINE_MISMATCH"):
        store.bind_extraction(ref, text="first\nsecond", passages=[{"text": "first", "locator": {"page": 1, "line": 2}}],
                              pages=[{"page": 1, "text": "first\nsecond"}])
    failed = capture(store, status=403)
    store.verify_capture(failed, require_qualifying_response=False)
    with pytest.raises(PilotEvidenceError, match="RESPONSE_NOT_QUALIFIABLE"):
        store.bind_extraction(failed, text="error", passages=[{"text": "error", "locator": {"paragraph": 1}}])


def test_exclusive_capsule_and_content_encoding_boundary(tmp_path):
    root = tmp_path / "capsule"
    store = PilotEvidenceStore(root)
    with pytest.raises(FileExistsError):
        PilotEvidenceStore(root)
    encoded = capture(store, encoding="gzip", body=b"compressed-bytes")
    receipt, body = store.verify_capture(encoded, require_qualifying_response=False)
    assert receipt["content_encoding"] == "gzip" and body == b"compressed-bytes"
    with pytest.raises(PilotEvidenceError, match="CONTENT_ENCODING_UNSUPPORTED"):
        store.verify_capture(encoded)
    encoded_list = capture(store, encoding="gzip, br", body=b"encoded-list")
    assert store.verify_capture(encoded_list, require_qualifying_response=False)[0]["content_encoding"] == "gzip, br"
    with pytest.raises(PilotEvidenceError, match="CONTENT_ENCODING_UNSUPPORTED"):
        store.verify_capture(encoded_list)


def test_discontinuous_redirect_and_unsafe_url_are_rejected(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsule")
    arguments = {"body": b"sample", "requested_url": "https://example.org/start", "final_url": "https://example.org/final",
                 "redirects": [], "retrieved_at": "2099-01-02T12:00:00+00:00", "content_type": "text/html", "status": 200}
    with pytest.raises(PilotEvidenceError, match="REDIRECT_CHAIN_INVALID"):
        store.capture(**arguments)
    arguments.update(requested_url="https://127.0.0.1/start", final_url="https://127.0.0.1/start")
    with pytest.raises(PilotEvidenceError, match="CAPSULE_URL_UNSAFE"):
        store.capture(**arguments)


def test_interrupted_capture_cannot_be_replayed_as_complete(tmp_path, monkeypatch):
    import dragon.pilot_evidence as evidence
    store = PilotEvidenceStore(tmp_path / "capsule")
    publish = evidence._publish_once
    def interrupted(path, data):
        if path.name.endswith(".response.json"):
            raise OSError("simulated interruption")
        return publish(path, data)
    monkeypatch.setattr(evidence, "_publish_once", interrupted)
    with pytest.raises(OSError, match="simulated interruption"):
        capture(store)
    body = next(store.root.glob("*.body"))
    with pytest.raises(PilotEvidenceError, match="CAPSULE_FILE_MISSING_OR_UNSAFE"):
        store.verify_capture({"artifact_id": body.stem, "receipt_sha256": "0" * 64})


def test_preserved_pdf_bytes_feed_existing_extractor_and_page_locator(tmp_path):
    output = BytesIO()
    document = canvas.Canvas(output)
    document.drawString(40, 750, "Date de publication: 13/11/2026")
    document.drawString(40, 720, "The public authority published its audit report.")
    document.save()
    store = PilotEvidenceStore(tmp_path / "capsule")
    ref = capture(store, body=output.getvalue())
    receipt, original = store.verify_capture(ref)
    extracted = extract_structured_document(original, content_type="application/pdf", source_url=receipt["final_url"])
    assert extracted["response_body_sha256"] == receipt["body_sha256"]
    assert extracted["published_at"] == "2026-11-13"
    passage = "The public authority published its audit report."
    bound = store.bind_extraction(ref, text=extracted["text"], passages=[{"text": passage, "locator": {"page": 1, "line": 2}}],
                                  pages=extracted["structured_fields"]["pdf_pages"])
    assert store.verify_extraction(bound)["extracted_text_sha256"] == extracted["content_hash"]
