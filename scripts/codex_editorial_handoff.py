#!/usr/bin/env python3
"""Interactive file transport for the existing editorial command contract.

No model, search, or network execution takes place here. DRAGON remains the
owner of response validation, evidence qualification, budgets, and recovery.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jsonschema import Draft202012Validator

from scripts.codex_editorial_provider import prepare_codex_request, validate_prepared_request
from dragon.provider_schema import serialized_json, text_hash


def exchange(directory: Path, operation: str, payload: dict) -> object:
    """Export an immutable request; consume only a response to those exact bytes.

    A missing response exits immediately; a caller can supply the response and
    retry the same request. Repairs naturally receive a different request ID.
    This transport never manufactures an unattended healthcheck or acceptance.
    """
    prepared = prepare_codex_request(operation, payload)
    validate_prepared_request(prepared, operation, payload)
    encoded = serialized_json(prepared)
    identity = text_hash(encoded)
    request_dir = directory / operation / identity
    request_dir.mkdir(parents=True, exist_ok=True)
    request_path = request_dir / "request.json"
    try:
        with request_path.open("x", encoding="utf-8", newline="") as stream:
            stream.write(encoded)
    except FileExistsError:
        if request_path.read_bytes() != encoded.encode("utf-8"):
            raise ValueError("HANDOFF_REQUEST_CHANGED")
    response_path = request_dir / "response.json"
    if not response_path.is_file():
        raise ValueError(f"EDITORIAL_HANDOFF_REQUIRED: {request_path}")
    envelope = json.loads(response_path.read_text(encoding="utf-8"))
    if envelope.get("request_sha256") != identity:
        raise ValueError("HANDOFF_RESPONSE_REQUEST_MISMATCH")
    provenance = envelope.get("provenance", {})
    if (provenance.get("kind") not in {"INTERACTIVE_CODEX", "OFFLINE_FIXTURE"}
            or not isinstance(provenance.get("evidence"), str)
            or not provenance["evidence"].strip()):
        raise ValueError("HANDOFF_PROVENANCE_REQUIRED")
    value = envelope["response"]
    Draft202012Validator(json.loads(prepared["schema_text"])).validate(value)
    # Match codex_editorial_provider.py's stdout contract, including unwrapping.
    return value["articles"] if operation == "articles" else value


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff-directory", required=True, type=Path)
    parser.add_argument("--operation", required=True, choices=("healthcheck", "research", "articles"))
    args = parser.parse_args()
    try:
        if args.operation == "healthcheck":
            raise ValueError("INTERACTIVE_HANDOFF_NOT_UNATTENDED: native provider qualification required")
        value = exchange(args.handoff_directory, args.operation, json.load(sys.stdin))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(value, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
