"""Bounded local extraction for structured documents and table-oriented sources."""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO, StringIO
import csv
import hashlib
import json
from pathlib import PurePosixPath
import re
import unicodedata
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


class DocumentExtractionError(RuntimeError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


MATERIAL_TYPES = {
    "application/pdf": "PDF",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "XLSX",
    "text/csv": "CSV",
    "application/csv": "CSV",
    "application/json": "JSON",
    "text/json": "JSON",
}

MAX_ZIP_MEMBERS = 2_000
MAX_UNCOMPRESSED_BYTES = 25_000_000


def _safe_zip(payload: bytes) -> ZipFile:
    try:
        archive = ZipFile(BytesIO(payload))
    except BadZipFile as exc:
        raise DocumentExtractionError("DOCUMENT_ARCHIVE_INVALID", str(exc)) from exc
    members = archive.infolist()
    if len(members) > MAX_ZIP_MEMBERS:
        archive.close()
        raise DocumentExtractionError("DOCUMENT_ARCHIVE_LIMIT_EXCEEDED", "too many members")
    if sum(item.file_size for item in members) > MAX_UNCOMPRESSED_BYTES:
        archive.close()
        raise DocumentExtractionError("DOCUMENT_ARCHIVE_LIMIT_EXCEEDED", "expanded bytes exceed limit")
    for item in members:
        path = PurePosixPath(item.filename)
        if path.is_absolute() or ".." in path.parts:
            archive.close()
            raise DocumentExtractionError("DOCUMENT_ARCHIVE_UNSAFE_PATH", item.filename)
    return archive


def _footer_order_correction(plain: str, layout: str | None, footer: str | None) -> dict | None:
    """Correct only a geometrically identified footer moved across the body.

    The entire remaining character sequence must agree, in order, ignoring
    whitespace only. Never sort values or erase an arbitrary matching digit.
    """
    if not footer or layout is None:
        return None
    first, last = plain.strip().splitlines(), layout.strip().splitlines()
    if len(first) < 2 or len(last) < 2 or first[0].strip() != footer or last[-1].strip() != footer:
        return None
    a, b = "\n".join(first[1:]), "\n".join(last[:-1])
    if re.sub(r"\s", "", a) != re.sub(r"\s", "", b):
        return None
    return {"method": "GEOMETRIC_FOOTER_ORDER_ONLY", "footer": footer,
            "body_ordered_characters_equal": True}


def _folio_witnesses(candidates: list[dict | None]) -> dict[int, list[int]]:
    """Require three adjacent physical pages to identify a sequential folio.

    A number near an edge is not sufficient: labels must share the same offset
    from the physical page number, font scale and bottom-margin baseline.
    Left/right alternation is permitted. Missing/duplicate candidates break a run.
    """
    witnesses = {}
    for start in range(len(candidates) - 2):
        group = candidates[start:start + 3]
        if any(item is None for item in group):
            continue
        offsets = {int(item["text"]) - (start + index + 1) for index, item in enumerate(group)}
        if (len(offsets) != 1
                or max(item["y_fraction"] for item in group) - min(item["y_fraction"] for item in group) > .01
                or max(item["font_fraction"] for item in group) - min(item["font_fraction"] for item in group) > .005):
            continue
        for index in range(start, start + 3):
            witnesses.setdefault(index, list(range(start + 1, start + 4)))
    return witnesses


def _displaced_folio_correction(plain: str, layout: str | None, candidate: dict,
                                witness_pages: list[int]) -> dict | None:
    """Compare a displaced, witnessed folio without changing any extracted text.

    Unlike the older centered-footer case, the folio can follow a running header.
    Preserve every remaining line, character order and numeric-token boundary.
    Numeric columns/charts are deliberately outside this correction's scope.
    """
    if layout is None or len(witness_pages) != 3:
        return None
    footer = candidate["text"]
    a = [line.strip() for line in plain.splitlines() if line.strip()]
    b = [line.strip() for line in layout.splitlines() if line.strip()]
    pa = [index for index, line in enumerate(a) if line == footer]
    pb = [index for index, line in enumerate(b) if line == footer]
    if len(pa) != 1 or len(pb) != 1 or pb[0] != len(b) - 1 or pa[0] == len(a) - 1:
        return None
    a_body, b_body = a[:pa[0]] + a[pa[0] + 1:], b[:-1]
    # Refuse possible numeric columns, including split numeric tokens. This is
    # a conservative exclusion, not a table parser or an association verifier.
    columns = r"(?:^|\s)[+\-]?\d[\d.,%]*(?:\s{2,}[+\-]?\d[\d.,%]*)+(?=\s|$)"
    if any(re.search(columns, line) for line in b_body):
        return None
    if [re.sub(r"\s", "", line) for line in a_body] != [re.sub(r"\s", "", line) for line in b_body]:
        return None
    numbers = lambda lines: [re.findall(r"(?<!\w)[+\-]?(?:\d+(?:[.,]\d+)*|[.,]\d+)%?", line) for line in lines]
    if numbers(a_body) != numbers(b_body):
        return None
    return {"method": "GEOMETRIC_SEQUENTIAL_FOLIO_DISPLACEMENT", "footer": footer,
            "geometry": candidate, "witness_pages": witness_pages,
            "plain_nonempty_line": pa[0] + 1, "layout_nonempty_line": pb[0] + 1,
            "body_ordered_lines_equal": True, "numeric_tokens_equal": True}


def _pdf(payload: bytes) -> tuple[str | None, str | None, list[str], list[list[list[str]]], list[dict]]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(payload), strict=True)
        if reader.is_encrypted:
            raise DocumentExtractionError("DOCUMENT_PDF_ENCRYPTED", "encrypted PDF")
        sections = []
        checks = []
        folios = []
        for page_number, page in enumerate(reader.pages, 1):
            footers = []
            folio_candidates = []
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            geometry_supported = (getattr(page, "rotation", None) == 0 and list(page.cropbox) == list(page.mediabox)
                                  and float(page.mediabox.left) == float(page.mediabox.bottom) == 0)
            def inspect_footer(text, cm, tm, font, size):
                # Restrict to untransformed standalone decimal text, centered
                # within the bottom 10% of this page; transformed RTL stays out.
                if (cm == [1, 0, 0, 1, 0, 0] and text.strip().isascii()
                        and text.strip().isdecimal() and 0 <= tm[5] < height * .1
                        and width * .4 < tm[4] < width * .6):
                    footers.append(text.strip())
                if (geometry_supported and cm == [1, 0, 0, 1, 0, 0] and tm[:4] == [1, 0, 0, 1]
                        and text.strip().isascii() and text.strip().isdecimal() and len(text.strip()) <= 6
                        and 0 < tm[5] < height * .05 and 0 < size < height * .03
                        and (0 < tm[4] < width * .2 or width * .8 < tm[4] < width)):
                    folio_candidates.append({"text": text.strip(), "x": tm[4], "y": tm[5],
                        "width": width, "height": height, "font_size": size,
                        "y_fraction": tm[5] / height, "font_fraction": size / height,
                        "cm": list(cm), "tm": list(tm)})
            plain = (page.extract_text(visitor_text=inspect_footer) or "").strip()
            sections.append(plain)
            folios.append(folio_candidates[0] if len(folio_candidates) == 1 else None)
            try:
                layout = (page.extract_text(extraction_mode="layout") or "").strip()
            except Exception:
                layout = None
            def digits(value: str) -> str:
                return "".join(str(unicodedata.digit(char)) for char in value if char.isdecimal())
            plain_digits = digits(plain)
            layout_digits = digits(layout) if layout is not None else None
            # Equal digit streams do not prove integrity if both extractors
            # replaced an unknown glyph. Never infer what that glyph contained.
            replacement = "\ufffd" in plain or (layout is not None and "\ufffd" in layout)
            control = any(unicodedata.category(char) == "Cc" and char not in "\n\r\t"
                          for char in plain + (layout or ""))
            state = ("TEXT_EXTRACTION_REPLACEMENT_CHARACTER" if replacement else
                     "TEXT_EXTRACTION_CONTROL_CHARACTER" if control else
                     "UNCHECKED" if layout is None else
                     "NUMERIC_EXTRACTION_DISAGREEMENT" if plain_digits != layout_digits else "CONSISTENT")
            correction = _footer_order_correction(plain, layout, footers[0] if len(footers) == 1 else None)
            if state == "NUMERIC_EXTRACTION_DISAGREEMENT" and correction:
                state = "CONSISTENT"
            checks.append({"page": page_number, "state": state, "plain_digits": plain_digits,
                           "layout_digits": layout_digits, "layout_text": layout,
                           "ordering_correction": correction,
                           "replacement_character": replacement, "control_character": control})
        for index, witnesses in _folio_witnesses(folios).items():
            check = checks[index]
            if check["state"] != "NUMERIC_EXTRACTION_DISAGREEMENT":
                continue
            correction = _displaced_folio_correction(sections[index], check["layout_text"], folios[index], witnesses)
            if correction:
                check.update(state="CONSISTENT", ordering_correction=correction)
        metadata = reader.metadata or {}
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError("DOCUMENT_PDF_INVALID", str(exc)) from exc
    return metadata.get("/Title"), metadata.get("/Author"), sections, [], checks


def _docx(payload: bytes) -> tuple[str | None, str | None, list[str], list[list[list[str]]]]:
    with _safe_zip(payload) as archive:
        try:
            document = ElementTree.fromstring(archive.read("word/document.xml"))
        except (KeyError, ElementTree.ParseError) as exc:
            raise DocumentExtractionError("DOCUMENT_DOCX_INVALID", str(exc)) from exc
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        sections = []
        for paragraph in document.iter(namespace + "p"):
            value = "".join(node.text or "" for node in paragraph.iter(namespace + "t")).strip()
            if value:
                sections.append(value)
        tables = []
        for table in document.iter(namespace + "tbl"):
            rows = []
            for row in table.findall(".//" + namespace + "tr"):
                cells = []
                for cell in row.findall("./" + namespace + "tc"):
                    cells.append(" ".join(
                        (node.text or "").strip()
                        for node in cell.iter(namespace + "t")
                        if (node.text or "").strip()
                    ))
                if cells:
                    rows.append(cells)
            if rows:
                tables.append(rows)
        title = author = None
        try:
            core = ElementTree.fromstring(archive.read("docProps/core.xml"))
            title = next((node.text for node in core.iter() if node.tag.endswith("}title")), None)
            author = next((node.text for node in core.iter() if node.tag.endswith("}creator")), None)
        except (KeyError, ElementTree.ParseError):
            pass
    return title, author, sections, tables


def _xlsx_cell(cell: ElementTree.Element, shared: list[str]) -> str:
    namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    value = cell.find(namespace + "v")
    if cell.get("t") == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(namespace + "t"))
    raw = value.text if value is not None and value.text is not None else ""
    if cell.get("t") == "s" and raw.isdigit() and int(raw) < len(shared):
        return shared[int(raw)]
    return raw


def _xlsx(payload: bytes) -> tuple[str | None, str | None, list[str], list[list[list[str]]]]:
    with _safe_zip(payload) as archive:
        namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        shared = []
        try:
            strings = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(node.text or "" for node in item.iter(namespace + "t")) for item in strings]
        except KeyError:
            pass
        except ElementTree.ParseError as exc:
            raise DocumentExtractionError("DOCUMENT_XLSX_INVALID", str(exc)) from exc
        tables = []
        sheet_names = sorted(
            item.filename for item in archive.infolist()
            if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", item.filename)
        )
        if not sheet_names:
            raise DocumentExtractionError("DOCUMENT_XLSX_INVALID", "no worksheets")
        for sheet_name in sheet_names:
            try:
                sheet = ElementTree.fromstring(archive.read(sheet_name))
            except ElementTree.ParseError as exc:
                raise DocumentExtractionError("DOCUMENT_XLSX_INVALID", str(exc)) from exc
            rows = [
                [_xlsx_cell(cell, shared) for cell in row.findall(namespace + "c")]
                for row in sheet.iter(namespace + "row")
            ]
            tables.append([row for row in rows if row])
    sections = [" | ".join(row) for table in tables for row in table]
    return None, None, sections, tables


def _csv(payload: bytes) -> tuple[str | None, str | None, list[str], list[list[list[str]]]]:
    try:
        text = payload.decode("utf-8-sig", errors="strict")
    except UnicodeError as exc:
        raise DocumentExtractionError("DOCUMENT_TEXT_ENCODING_INVALID", str(exc)) from exc
    rows = [row for row in csv.reader(StringIO(text)) if row]
    return None, None, [" | ".join(row) for row in rows], [rows] if rows else []


def _json(payload: bytes) -> tuple[str | None, str | None, list[str], list[list[list[str]]]]:
    try:
        value = json.loads(payload.decode("utf-8", errors="strict"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise DocumentExtractionError("DOCUMENT_JSON_INVALID", str(exc)) from exc
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)
    tables = []
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        headers = sorted({key for item in value for key in item})
        tables.append([headers, *[[str(item.get(key, "")) for key in headers] for item in value]])
    title = value.get("title") if isinstance(value, dict) and isinstance(value.get("title"), str) else None
    return title, None, [canonical], tables


def _pdf_publication_date(pages: list[str]) -> dict:
    """Read only explicitly labelled publication dates, never PDF creation dates."""
    from dragon.discovery import _normalized_article_date

    candidates = []
    arabic_months = {
        "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4,
        "ماي": 5, "مايو": 5, "يونيو": 6, "يوليوز": 7, "يوليو": 7,
        "غشت": 8, "أغسطس": 8, "اغسطس": 8, "شتنبر": 9, "سبتمبر": 9,
        "أكتوبر": 10, "اكتوبر": 10, "نونبر": 11, "نوفمبر": 11,
        "دجنبر": 12, "ديسمبر": 12,
    }
    label = re.compile(r"^(?:date de publication|publié le|publie le|نشر في|تاريخ النشر)\s*[:：]?\s*(.+?)\s*$", re.I)
    for page_number, page in enumerate(pages, 1):
        for line_number, line in enumerate(page.splitlines(), 1):
            # Normalize presentation-form glyphs only. This never reverses
            # visual-order text or repairs missing/reordered digits.
            match = label.fullmatch(unicodedata.normalize("NFKC", line).strip())
            if not match:
                continue
            raw = match.group(1).strip()
            digits = raw.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
            _, normalized, precision = _normalized_article_date(digits)
            date_normalization = None
            month_match = re.fullmatch(r"([0-9]{1,2})\s+([\u0600-\u06ff]+)\s+([0-9]{4})", digits)
            if not normalized and month_match and month_match[2] in arabic_months:
                try:
                    normalized = datetime(int(month_match[3]), arabic_months[month_match[2]], int(month_match[1])).date().isoformat()
                    precision = "DATE"
                    date_normalization = "ARABIC_MONTH_NAME_V1"
                except ValueError:
                    pass
            # Without a named month, accept day-first only when month-first
            # is impossible. Preserve ambiguity rather than guessing locale.
            numeric_match = re.fullmatch(r"([0-9]{1,2})([/-])([0-9]{1,2})\2([0-9]{4})", digits)
            if not normalized and numeric_match and int(numeric_match[1]) > 12:
                try:
                    normalized = datetime(int(numeric_match[4]), int(numeric_match[3]), int(numeric_match[1])).date().isoformat()
                    precision = "DATE"
                    date_normalization = "UNAMBIGUOUS_DAY_FIRST_V1"
                except ValueError:
                    pass
            candidates.append({"raw": raw, "normalized": normalized, "precision": precision,
                               "source_line": line.strip(), "label_normalization": "UNICODE_NFKC",
                               "date_normalization": date_normalization, "locator": {"page": page_number, "line": line_number}})
    values = {item["normalized"] for item in candidates if item["normalized"]}
    unresolved = any(not item["normalized"] for item in candidates)
    if len(values) == 1 and not unresolved:
        return {**candidates[0], "source": "PDF_EXPLICIT_PUBLICATION_LABEL", "kind": "PUBLICATION", "candidates": candidates}
    return {"raw": None, "normalized": None, "source": "PDF_EXPLICIT_PUBLICATION_LABEL",
            "kind": "PUBLICATION", "precision": "CONFLICT" if len(values) > 1 or unresolved else None,
            "candidates": candidates}


def extract_structured_document(
    payload: bytes,
    *,
    content_type: str,
    source_url: str,
    retrieved_at: str | None = None,
) -> dict:
    material_type = MATERIAL_TYPES.get(content_type)
    if not material_type:
        raise DocumentExtractionError("DOCUMENT_TYPE_UNSUPPORTED", content_type)
    parser = {"PDF": _pdf, "DOCX": _docx, "XLSX": _xlsx, "CSV": _csv, "JSON": _json}[material_type]
    if material_type == "PDF":
        title, author, sections, tables, pdf_checks = parser(payload)
    else:
        title, author, sections, tables = parser(payload)
        pdf_checks = []
    pdf_pages = list(sections) if material_type == "PDF" else []
    sections = [" ".join(value.split()) for value in sections if value and value.strip()]
    text = "\n\n".join(sections).strip()
    if len(text) < 20:
        raise DocumentExtractionError("DOCUMENT_EXTRACTION_EMPTY", source_url)
    links = sorted(set(re.findall(r"https://[^\s<>()\]\[{}]+", text)))
    structured_fields = {}
    # Preserve only explicitly labelled portal/document fields.  This is
    # metadata for downstream event extraction, never an inferred value.
    if material_type == "JSON":
        try:
            value = json.loads(payload.decode("utf-8", errors="strict"))
        except (UnicodeError, json.JSONDecodeError):
            value = None
        if isinstance(value, dict):
            for key in ("notice_number", "reference", "publication_date", "deadline", "issuer", "status", "category", "description", "effective_start", "effective_end"):
                if key in value and value[key] not in (None, "", []):
                    structured_fields[key] = value[key]
    elif tables and tables[0]:
        headers = [str(item).strip().casefold() for item in tables[0][0]]
        if headers and any(item in headers for item in ("notice_number", "reference", "deadline", "issuer", "status", "category")):
            row = tables[0][1] if len(tables[0]) > 1 else []
            structured_fields = {
                headers[index]: row[index] for index in range(min(len(headers), len(row)))
                if headers[index] in {"notice_number", "reference", "publication_date", "deadline", "issuer", "status", "category", "description"} and row[index] not in (None, "")
            }
    if pdf_pages:
        structured_fields["pdf_pages"] = [{"page": index, "text": page} for index, page in enumerate(pdf_pages, 1)]
        structured_fields["pdf_extraction_integrity"] = {
            "state": "UNRESOLVED" if any(item["state"] != "CONSISTENT" for item in pdf_checks) else "CONSISTENT",
            "method": "PYPDF_PLAIN_VS_LAYOUT_DIGIT_SEQUENCE", "pages": pdf_checks,
        }
    publication_date = _pdf_publication_date(pdf_pages) if pdf_pages else None
    if publication_date and structured_fields["pdf_extraction_integrity"]["state"] != "CONSISTENT":
        publication_date = {**publication_date, "normalized": None, "precision": "CONFLICT",
                            "reason": "PDF_NUMERIC_EXTRACTION_UNRESOLVED"}
    return {
        "canonical_url": source_url,
        "discovered_url": source_url,
        "title": title or PurePosixPath(urlsplit(source_url).path).name or None,
        "author": author,
        "publisher": urlsplit(source_url).hostname,
        "published_at": publication_date.get("normalized") if publication_date else None,
        "publication_date": publication_date,
        "retrieved_at": retrieved_at or datetime.now(timezone.utc).isoformat(),
        "fetch_status": "FETCHED",
        "http_status": 200,
        "content_type": content_type,
        "material_type": material_type,
        "extraction_method": f"dragon-structured-{material_type.casefold()}",
        "extraction_quality": "HIGH" if len(text) >= 1_000 else "MEDIUM",
        "quality_score": min(1.0, round(len(text) / 1_000, 3)),
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "response_body_sha256": hashlib.sha256(payload).hexdigest(),
        "language": None,
        "text": text,
        "sections": sections,
        "tables": tables,
        "structured_fields": structured_fields,
        "links": links,
        "verification_status": "EXTRACTED_NOT_VERIFIED",
    }
