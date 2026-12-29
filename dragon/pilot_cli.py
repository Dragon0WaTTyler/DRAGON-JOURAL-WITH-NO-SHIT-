"""Explicit operator entry point for a separately authorized source-only pilot."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from dragon.pilot_runner import PilotRun, replay_pilot, verify_pilot_manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="DRAGON source-only pilot; separate authorization is required")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="start one source-only pilot using separately authorized inputs")
    run.add_argument("--repository", required=True, type=Path)
    run.add_argument("--inputs", required=True, type=Path)
    run.add_argument("--approval-reference", required=True)
    verify = commands.add_parser("verify", help="verify a pinned pilot manifest without network access")
    verify.add_argument("--root", required=True, type=Path)
    verify.add_argument("--manifest-sha256", required=True)
    replay = commands.add_parser("replay", help="replay pinned inputs without network access")
    replay.add_argument("--root", required=True, type=Path)
    replay.add_argument("--manifest-sha256", required=True)
    replay.add_argument("--reviews", type=Path)
    replay.add_argument("--reviewer", action="append", default=[])
    args = parser.parse_args(argv)
    if args.command == "run":
        inputs = json.loads(args.inputs.read_text(encoding="utf-8"))
        if not isinstance(inputs, dict) or not {"rounds", "config", "packet", "coverage", "readiness"}.issubset(inputs):
            parser.error("inputs must include rounds, config, packet, coverage and readiness")
        if set(inputs) - {"rounds", "config", "packet", "coverage", "readiness", "targeting", "closed_at"}:
            parser.error("unrecognized input fields")
        result = PilotRun(args.repository, args.approval_reference).run(**inputs)
    elif args.command == "verify":
        result = verify_pilot_manifest(args.root, args.manifest_sha256)
    else:
        reviews = json.loads(args.reviews.read_text(encoding="utf-8")) if args.reviews else {}
        result = replay_pilot(args.root, args.manifest_sha256, reviews=reviews, authorized_reviewers=set(args.reviewer))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
