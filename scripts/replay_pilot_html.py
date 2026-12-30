"""Offline, code-point-safe extraction diagnostics for preserved HTML bodies.

No transport is constructed. The supplied body must match its preserved hash.
Output is a new UTF-8 JSON file; console output is ASCII-safe.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dragon.discovery import FetchResponse, fetch_and_extract_source


def analyze(body: bytes, receipt: dict, sealed: dict) -> dict:
    if hashlib.sha256(body).hexdigest() != receipt["body_sha256"]:
        raise ValueError("BODY_HASH_MISMATCH")
    decoded = body.decode("utf-8", errors="strict")
    from trafilatura.utils import decode_file, load_html
    tree = load_html(body)
    response = FetchResponse(receipt["final_url"], receipt["status"], receipt["content_type"], body)
    extracted = fetch_and_extract_source(receipt["final_url"], transport=lambda *_: response)
    text = extracted["text"]
    return {
        "body_sha256": receipt["body_sha256"], "url": receipt["final_url"],
        "http_charset": "NOT_PRESERVED_BY_ORIGINAL_TRANSPORT",
        "html_declarations": re.findall(r'<meta[^>]*charset[^>]*>', decoded, re.I),
        "parser_input_type": "bytes", "backend": extracted["extraction_method"],
        "replacement_counts": {"strict_utf8": decoded.count("\ufffd"),
                               "backend_decode": decode_file(body).count("\ufffd"),
                               "parsed_tree": "".join(tree.itertext()).count("\ufffd"),
                               "production_text": text.count("\ufffd")},
        "sealed_text_sha256": sealed["extracted_text_sha256"],
        "replayed_text_sha256": extracted["content_hash"],
        "matches_sealed_text": extracted["content_hash"] == sealed["extracted_text_sha256"],
        "numeric_sequences": re.findall(r"[0-9٠-٩۰-۹]+(?:[.,/:-][0-9٠-٩۰-۹]+)*", text),
        "text": text, "title": extracted["title"], "publication_date": extracted["publication_date"],
        "links": extracted["links"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    index = json.loads((args.fixtures / "index.json").read_text(encoding="utf-8"))
    results = [analyze((args.fixtures / row["file"]).read_bytes(), row["receipt"], row["extraction"])
               for row in index]
    data = (json.dumps(results, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with args.output.open("xb") as stream:
        stream.write(data)
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(data).hexdigest(),
                      "matches_sealed": [r["matches_sealed_text"] for r in results]}))


if __name__ == "__main__":
    main()
