"""Immutable, local response capsules for the source-only evidence pilot.

This module performs no network I/O and grants no authorization.  A guarded
transport must capture a response before passing it to the existing extractor.
The response body is the HTTP message body after transfer framing is removed;
content decoding is not performed here. Encoded bodies are preserved, but
cannot qualify until an explicitly audited decoding path exists.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from dragon.discovery import assess_source_url


class PilotEvidenceError(ValueError):
    """A capsule is incomplete, altered, unsafe, or outside its limits."""


_ID = re.compile(r"[0-9a-f]{32}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
MAX_BODY_BYTES = 10_000_000
MAX_TEXT_BYTES = 20_000_000


def _redirect_metadata(response_url: str, location: str | None) -> dict:
    """Record Location as redacted observation, never as request authority.

    Raw header values, userinfo, query strings and fragments are not retained.
    Parsing is local only: no DNS, URL fetching or destination-policy expansion.
    """
    result = {"format": "SANITIZED_HTTP_LOCATION_V1", "state": "MISSING",
              "destination": None, "redacted_components": []}
    if location is None or location == "":
        return result
    result["state"] = "MALFORMED"
    if (not isinstance(location, str) or len(location) > 8192
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in location)
            or "\\" in location):
        return result
    try:
        if re.search(r"%(?![0-9a-fA-F]{2})", location):
            return result
        supplied = urlsplit(location)
        if (supplied.scheme or location.startswith("//")) and not supplied.netloc:
            return result
        target = urlsplit(urljoin(response_url, location))
        host = (target.hostname or "").encode("idna").decode("ascii").lower().rstrip(".")
        port = target.port  # Reject invalid or out-of-range ports before storing.
        decoded_path = unquote(target.path)
        if (target.scheme not in {"http", "https"} or not host
                or any(ord(char) < 32 or ord(char) == 127 or char == "\\" for char in decoded_path)
                or not re.fullmatch(r"[a-z0-9.:-]+", host)):
            return result
        # urlsplit validates bracketed IPv6; ordinary host labels must be DNS-shaped.
        if ":" not in host and any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                   for label in host.split(".")):
            return result
        redacted = []
        if target.username is not None or target.password is not None:
            redacted.append("USERINFO")
        if target.query:
            redacted.append("QUERY")
        if target.fragment:
            redacted.append("FRAGMENT")
        authority = f"[{host}]" if ":" in host else host
        if port is not None:
            authority += f":{port}"
        path = quote(target.path or "/", safe="/:@-._~!$&'()*+,;=%")
        destination = urlunsplit((target.scheme, authority, path, "", ""))
        source_host = (urlsplit(response_url).hostname or "").encode("idna").decode("ascii").lower().rstrip(".")
        result.update(state="SAME_HOST" if host == source_host else "CROSS_HOST",
                      destination=destination, redacted_components=redacted)
    except (ValueError, UnicodeError):
        pass
    return result


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _json(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _check_passages(text: str, passages: list[dict], pages: list[dict]) -> None:
    if not isinstance(pages, list) or not isinstance(passages, list) or not passages:
        raise PilotEvidenceError("EXTRACTION_LOCATORS_INVALID")
    if any(not isinstance(page, dict) or type(page.get("page")) is not int or page["page"] < 1
           or not isinstance(page.get("text"), str)
           or (page["text"] not in text and " ".join(page["text"].split()) not in text) for page in pages):
        raise PilotEvidenceError("EXTRACTED_PAGES_INVALID")
    by_page = {page["page"]: page["text"] for page in pages}
    if len(by_page) != len(pages):
        raise PilotEvidenceError("EXTRACTED_PAGES_INVALID")
    for item in passages:
        if (not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"]
                or not isinstance(item.get("locator"), dict) or not item["locator"]):
            raise PilotEvidenceError("EXTRACTION_LOCATORS_INVALID")
        locator = item["locator"]
        page = locator.get("page")
        if page is not None and (type(page) is not int or page not in by_page):
            raise PilotEvidenceError("PASSAGE_PAGE_MISMATCH")
        scope = by_page[page] if page is not None else text
        if item["text"] not in scope:
            raise PilotEvidenceError("PASSAGE_PAGE_MISMATCH")
        line = locator.get("line")
        if line is not None:
            lines = scope.splitlines()
            if type(line) is not int or not 1 <= line <= len(lines) or item["text"] not in lines[line - 1]:
                raise PilotEvidenceError("PASSAGE_LINE_MISMATCH")
        paragraph = locator.get("paragraph")
        if paragraph is not None:
            paragraphs = [part.strip() for part in re.split(r"\n\s*\n|(?<=[.!؟。])\s+(?=[A-ZÀ-ÖØ-ÞА-Я\u0600-\u06ff])", scope) if part.strip()]
            if type(paragraph) is not int or not 1 <= paragraph <= len(paragraphs) or item["text"] not in paragraphs[paragraph - 1]:
                raise PilotEvidenceError("PASSAGE_PARAGRAPH_MISMATCH")
        if page is None and line is None and paragraph is None:
            raise PilotEvidenceError("EXTRACTION_LOCATORS_INVALID")


def _publish_once(path: Path, data: bytes) -> None:
    """Publish complete bytes atomically without replacing an existing file."""
    fd, temporary = tempfile.mkstemp(prefix=".pilot-", dir=path.parent)
    temp = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link makes the completed file visible atomically and fails
        # if the destination already exists; unlike replace it cannot clobber.
        os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class PilotEvidenceStore:
    """A new, exclusively created local capsule directory; never a run archive."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=False)
        if self.root.is_symlink():
            raise PilotEvidenceError("CAPSULE_SYMLINK_FORBIDDEN")

    def linked_publication_date(self, parent_reference: dict, attachment_reference: dict) -> dict:
        """Bind a publication date to an explicitly linked, cover-matched document.

        This establishes publication provenance only, never issuer/event role.
        Both original responses and the attachment extraction are reverified.
        """
        from dragon.discovery import extract_article_metadata, _extract_html_anchor_links
        from urllib.parse import urlsplit
        parent, html = self.verify_capture(parent_reference)
        attachment, _ = self.verify_capture(attachment_reference)
        extraction = self.verify_extraction(attachment_reference)
        if parent["content_type"] not in {"text/html", "application/xhtml+xml"}:
            raise PilotEvidenceError("PUBLICATION_PARENT_NOT_HTML")
        parent_url, document_url = parent["final_url"], attachment["final_url"]
        links = _extract_html_anchor_links(html, base_url=parent_url)
        if (urlsplit(parent_url).hostname != urlsplit(document_url).hostname
                or document_url not in {item["url"] for item in links}):
            raise PilotEvidenceError("PUBLICATION_ATTACHMENT_LINK_MISSING")
        metadata = extract_article_metadata(html, canonical_url=parent_url)
        def words(text):
            return " ".join(re.findall(r"\w+", str(text).casefold()))
        title = words(metadata.get("signals", {}).get("h1"))
        publisher = words((metadata.get("publisher") or {}).get("name"))
        pages = extraction.get("pages") or []
        cover_text = pages[0].get("text", "") if pages and pages[0].get("page") == 1 else ""
        cover = words(cover_text)
        if len(title.split()) < 6 or not publisher or publisher not in cover:
            raise PilotEvidenceError("PUBLICATION_DOCUMENT_IDENTITY_UNRESOLVED")
        publication = metadata.get("publication_date") or {}
        if publication.get("kind") != "PUBLICATION" or not publication.get("normalized"):
            raise PilotEvidenceError("PUBLICATION_DATE_UNRESOLVED")
        identity = "EXACT_LINK_TITLE_AND_COVER_PUBLISHER"
        cover_date = None
        if title not in cover:
            # Some official announcement headings describe a linked press
            # release without repeating its cover heading verbatim. Accept
            # that relationship only when every substantive heading token,
            # including its reporting period, occurs on the linked cover and
            # the cover's explicit French document date matches the dated
            # announcement. Exact URL linkage and issuer checks above remain
            # mandatory; this does not inherit identity from a same-site page.
            heading_tokens = set(title.split()) - {
                "la", "le", "les", "de", "des", "du", "au", "aux", "a", "à",
                "son", "sa", "ses", "publie", "publient", "publier", "titre",
            }
            if len(heading_tokens) < 5 or not heading_tokens.issubset(set(cover.split())):
                raise PilotEvidenceError("PUBLICATION_DOCUMENT_IDENTITY_UNRESOLVED")
            month_numbers = {
                "janvier": 1, "février": 2, "fevrier": 2, "mars": 3,
                "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
                "août": 8, "aout": 8, "septembre": 9, "octobre": 10,
                "novembre": 11, "décembre": 12, "decembre": 12,
            }
            date_pattern = re.compile(r"^\s*[^\n,]+,\s*le\s+(\d{1,2})\s+([A-Za-zÀ-ÿ]+)\s+(\d{4})\s*$", re.I)
            for line_number, line in enumerate(cover_text.splitlines(), 1):
                match = date_pattern.fullmatch(line)
                if match and match[2].casefold() in month_numbers:
                    try:
                        cover_day = datetime(int(match[3]), month_numbers[match[2].casefold()], int(match[1])).date()
                    except ValueError:
                        continue
                    if cover_day.isoformat() == str(publication["normalized"])[:10]:
                        cover_date = {"raw": line.strip(), "normalized": cover_day.isoformat(),
                                      "source": "ATTACHMENT_COVER_DATED_PLACE_V1",
                                      "locator": {"page": 1, "line": line_number}}
                        identity = "EXACT_LINK_SUBJECT_PERIOD_COVER_DATE_AND_PUBLISHER"
                        break
            if cover_date is None:
                raise PilotEvidenceError("PUBLICATION_DOCUMENT_IDENTITY_UNRESOLVED")
        bound = {**publication, "source": "HASH_BOUND_LINKED_PUBLICATION_PAGE",
                "page_date_source": publication.get("source"), "parent_reference": parent_reference,
                "document_title": metadata["signals"]["h1"], "publisher": metadata["publisher"],
                "attachment_reference": attachment_reference, "parent_url": parent_url,
                "attachment_url": document_url, "identity": identity}
        if cover_date is not None:
            bound["cover_document_date"] = cover_date
        return bound

    @classmethod
    def open(cls, root: Path) -> "PilotEvidenceStore":
        path = Path(root)
        if path.is_symlink() or not path.is_dir():
            raise PilotEvidenceError("CAPSULE_DIRECTORY_MISSING_OR_UNSAFE")
        instance = cls.__new__(cls)
        instance.root = path
        return instance

    def capture(self, *, body: bytes, requested_url: str, final_url: str,
                redirects: list[dict], retrieved_at: str, content_type: str,
                status: int, content_encoding: str = "identity", location: str | None = None) -> dict:
        if not isinstance(body, bytes) or len(body) > MAX_BODY_BYTES:
            raise PilotEvidenceError("BODY_INVALID_OR_TOO_LARGE")
        encoding = str(content_encoding).strip().casefold() or "identity"
        # Preserve even an unfamiliar encoding list; only identity is eligible
        # for extraction, and header control characters are not stored.
        if len(encoding) > 1000 or any(ord(character) < 32 or ord(character) == 127 for character in encoding):
            raise PilotEvidenceError("CONTENT_ENCODING_INVALID")
        if not requested_url or not final_url or not isinstance(redirects, list) or not content_type:
            raise PilotEvidenceError("RESPONSE_METADATA_INCOMPLETE")
        if len(redirects) > 23:
            raise PilotEvidenceError("REDIRECT_CHAIN_INVALID")
        current = requested_url
        for hop in redirects:
            if (not isinstance(hop, dict) or hop.get("from") != current
                    or hop.get("status") not in {301, 302, 303, 307, 308} or not isinstance(hop.get("to"), str)):
                raise PilotEvidenceError("REDIRECT_CHAIN_INVALID")
            current = hop["to"]
        if current != final_url:
            raise PilotEvidenceError("REDIRECT_CHAIN_INVALID")
        for url in (requested_url, final_url, *(hop["to"] for hop in redirects)):
            try:
                if assess_source_url(url)["state"] == "URL_UNSAFE":
                    raise PilotEvidenceError("CAPSULE_URL_UNSAFE")
            except (TypeError, ValueError) as exc:
                if isinstance(exc, PilotEvidenceError):
                    raise
                raise PilotEvidenceError("CAPSULE_URL_UNSAFE") from exc
        if type(status) is not int or not 100 <= status <= 599:
            raise PilotEvidenceError("HTTP_STATUS_INVALID")
        try:
            timestamp = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError("timezone required")
        except (ValueError, TypeError, AttributeError) as exc:
            raise PilotEvidenceError("RETRIEVAL_TIME_INVALID") from exc
        artifact_id = uuid4().hex
        receipt = {"schema_version": 1, "artifact_id": artifact_id, "requested_url": requested_url,
                   "final_url": final_url, "redirects": redirects, "retrieved_at": retrieved_at,
                   "content_type": content_type, "status": status, "bytes": len(body),
                   "body_sha256": _digest(body), "content_encoding": encoding,
                   "transport_decoding": "HTTP_TRANSFER_FRAMING_REMOVED_NO_CONTENT_DECODING"}
        if status in {301, 302, 303, 307, 308}:
            receipt["redirect_response"] = _redirect_metadata(final_url, location)
        receipt_bytes = _json(receipt)
        if len(receipt_bytes) > 1_000_000:
            raise PilotEvidenceError("RESPONSE_METADATA_TOO_LARGE")
        _publish_once(self.root / f"{artifact_id}.body", body)
        _publish_once(self.root / f"{artifact_id}.response.json", receipt_bytes)
        reference = {"artifact_id": artifact_id, "receipt_sha256": _digest(receipt_bytes)}
        self.verify_capture(reference, require_qualifying_response=False)
        return reference

    def verify_capture(self, reference: dict, *, require_qualifying_response: bool = True) -> tuple[dict, bytes]:
        artifact_id = reference.get("artifact_id") if isinstance(reference, dict) else None
        expected = reference.get("receipt_sha256") if isinstance(reference, dict) else None
        if not isinstance(artifact_id, str) or not _ID.fullmatch(artifact_id) or not isinstance(expected, str) or not _HASH.fullmatch(expected):
            raise PilotEvidenceError("CAPSULE_REFERENCE_INVALID")
        receipt_path, body_path = (self.root / f"{artifact_id}.response.json", self.root / f"{artifact_id}.body")
        if any(path.is_symlink() or not path.is_file() for path in (receipt_path, body_path)):
            raise PilotEvidenceError("CAPSULE_FILE_MISSING_OR_UNSAFE")
        try:
            receipt_bytes = receipt_path.read_bytes()
            if len(receipt_bytes) > 1_000_000 or _digest(receipt_bytes) != expected:
                raise PilotEvidenceError("CAPSULE_RECEIPT_HASH_MISMATCH")
            receipt = json.loads(receipt_bytes)
            if body_path.stat().st_size > MAX_BODY_BYTES:
                raise PilotEvidenceError("BODY_INVALID_OR_TOO_LARGE")
            body = body_path.read_bytes()
        except (OSError, ValueError, TypeError) as exc:
            if isinstance(exc, PilotEvidenceError):
                raise
            raise PilotEvidenceError("CAPSULE_READ_FAILED") from exc
        if (not isinstance(receipt, dict) or receipt.get("artifact_id") != artifact_id or receipt.get("bytes") != len(body)
                or receipt.get("body_sha256") != _digest(body)):
            raise PilotEvidenceError("CAPSULE_BODY_HASH_MISMATCH")
        status = receipt.get("status")
        if type(status) is not int or not 100 <= status <= 599:
            raise PilotEvidenceError("HTTP_STATUS_INVALID")
        if require_qualifying_response and (not body or not 200 <= status < 300):
            raise PilotEvidenceError("RESPONSE_NOT_QUALIFIABLE")
        if require_qualifying_response and receipt.get("content_encoding") != "identity":
            raise PilotEvidenceError("CONTENT_ENCODING_UNSUPPORTED")
        return receipt, body

    def bind_extraction(self, reference: dict, *, text: str, passages: list[dict], pages: list[dict] | None = None) -> dict:
        """Bind literal extracted passages and page numbers to preserved bytes."""
        receipt, _ = self.verify_capture(reference)
        if not isinstance(text, str) or not text or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
            raise PilotEvidenceError("EXTRACTED_TEXT_INVALID")
        pages = pages or []
        _check_passages(text, passages, pages)
        text_bytes = text.encode("utf-8")
        extraction = {"schema_version": 1, "artifact_id": receipt["artifact_id"],
                      "response_receipt_sha256": reference["receipt_sha256"], "body_sha256": receipt["body_sha256"],
                      "extracted_text_sha256": _digest(text_bytes), "extracted_text_bytes": len(text_bytes),
                      "passages": passages, "pages": pages}
        extraction_bytes = _json(extraction)
        if len(extraction_bytes) > MAX_TEXT_BYTES:
            raise PilotEvidenceError("EXTRACTION_TOO_LARGE")
        artifact_id = receipt["artifact_id"]
        _publish_once(self.root / f"{artifact_id}.text.utf8", text_bytes)
        _publish_once(self.root / f"{artifact_id}.extraction.json", extraction_bytes)
        bound = {**reference, "extraction_sha256": _digest(extraction_bytes)}
        self.verify_extraction(bound)
        return bound

    def verify_extraction(self, reference: dict) -> dict:
        receipt, _ = self.verify_capture(reference)
        artifact_id = receipt["artifact_id"]
        expected = reference.get("extraction_sha256")
        if not isinstance(expected, str) or not _HASH.fullmatch(expected):
            raise PilotEvidenceError("EXTRACTION_REFERENCE_INVALID")
        meta_path, text_path = self.root / f"{artifact_id}.extraction.json", self.root / f"{artifact_id}.text.utf8"
        if any(path.is_symlink() or not path.is_file() for path in (meta_path, text_path)):
            raise PilotEvidenceError("EXTRACTION_FILE_MISSING_OR_UNSAFE")
        try:
            if meta_path.stat().st_size > MAX_TEXT_BYTES or text_path.stat().st_size > MAX_TEXT_BYTES:
                raise PilotEvidenceError("EXTRACTION_TOO_LARGE")
            metadata_bytes, text_bytes = meta_path.read_bytes(), text_path.read_bytes()
            if _digest(metadata_bytes) != expected:
                raise PilotEvidenceError("EXTRACTION_RECEIPT_HASH_MISMATCH")
            metadata, text = json.loads(metadata_bytes), text_bytes.decode("utf-8", errors="strict")
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            if isinstance(exc, PilotEvidenceError):
                raise
            raise PilotEvidenceError("EXTRACTION_READ_FAILED") from exc
        if not isinstance(metadata, dict):
            raise PilotEvidenceError("EXTRACTION_IDENTITY_MISMATCH")
        _check_passages(text, metadata.get("passages"), metadata.get("pages"))
        if (metadata.get("artifact_id") != artifact_id or metadata.get("body_sha256") != receipt["body_sha256"]
                or metadata.get("response_receipt_sha256") != reference["receipt_sha256"]
                or metadata.get("extracted_text_bytes") != len(text_bytes)
                or metadata.get("extracted_text_sha256") != _digest(text_bytes)):
            raise PilotEvidenceError("EXTRACTION_IDENTITY_MISMATCH")
        return metadata

    def verify_passage(self, reference: dict, passage: str, locator: dict) -> None:
        """Verify an additional literal passage and locator against the bound text."""
        metadata = self.verify_extraction(reference)
        data = (self.root / f"{reference['artifact_id']}.text.utf8").read_bytes()
        if _digest(data) != metadata["extracted_text_sha256"]:
            raise PilotEvidenceError("EXTRACTION_IDENTITY_MISMATCH")
        text = data.decode("utf-8", errors="strict")
        _check_passages(text, [{"text": passage, "locator": locator}], metadata["pages"])
