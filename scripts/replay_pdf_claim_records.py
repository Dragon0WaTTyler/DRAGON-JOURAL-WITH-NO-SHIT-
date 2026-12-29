"""Replay preserved claim records against offline PDF extraction snapshots.

This tool never constructs a transport, invokes a provider or edits the capsule
store. Snapshots must retain the original body/text hashes. Output is a new
diagnostic file, not a qualification override or historical verdict replacement.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dragon.claim_support import resolve_claim_support
from dragon.deep_research_executor import _classification
from dragon.evidence_validation import validate_exact_page
from dragon.pilot_evidence import PilotEvidenceStore
from dragon.pilot_qualification import qualify_pilot_evidence


def replay(records: dict, snapshots: dict[str, dict], store: PilotEvidenceStore) -> list[dict]:
    results = []
    for original in records["records"]:
        reference = original["capsule"]
        receipt, _ = store.verify_capture(reference)
        extraction = store.verify_extraction(reference)
        source = snapshots[receipt["body_sha256"]]
        if (source["response_body_sha256"] != receipt["body_sha256"]
                or hashlib.sha256(source["text"].encode("utf8")).hexdigest() != extraction["extracted_text_sha256"]):
            raise ValueError("Replay snapshot does not retain the original body/text identity")
        candidate, action = deepcopy(source), deepcopy(original["action"])
        candidate.update(pilot_capsule=reference, requested_claim=deepcopy(action["requested_claim"]))
        support = resolve_claim_support(candidate)
        if support.get("passage"):
            store.verify_passage(reference, support["passage"], support["locator"])
        results.append({"claim": deepcopy(original["claim"]), "action": action,
                        "capsule": reference, "claim_support": support,
                        "exact_page_validation": validate_exact_page(deepcopy(candidate), action),
                        "native_classification": _classification(deepcopy(candidate), action, set(), evidence_store=store),
                        "pilot_qualification": qualify_pilot_evidence(deepcopy(candidate), action, store)})
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capsules", type=Path, required=True)
    parser.add_argument("--records", type=Path, action="append", required=True)
    parser.add_argument("--snapshot", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    def offline(*unused, **kwargs):
        raise RuntimeError("Network forbidden in PDF replay")
    socket.getaddrinfo = socket.create_connection = socket.socket.connect = offline
    snapshots = {}
    for path in args.snapshot:
        snapshot = json.loads(path.read_text(encoding="utf8"))
        identity = snapshot["response_body_sha256"]
        if identity in snapshots:
            raise ValueError("Duplicate body identity in snapshots")
        snapshots[identity] = snapshot
    store = PilotEvidenceStore.open(args.capsules)
    results = [result for path in args.records
               for result in replay(json.loads(path.read_text(encoding="utf8")), snapshots, store)]
    with args.output.open("x", encoding="utf8") as stream:
        json.dump({"mode": "OFFLINE_GENUINE_PDF_REPLAY", "records": results}, stream, ensure_ascii=True, indent=2)
    print(json.dumps({"evaluations": len(results), "direct_support": sum(
        r["claim_support"]["support_type"] == "DIRECT_SUPPORT" for r in results),
        "qualified": sum(r["pilot_qualification"]["eligible"] for r in results)}))


if __name__ == "__main__":
    main()
