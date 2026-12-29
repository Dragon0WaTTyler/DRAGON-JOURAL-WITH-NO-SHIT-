"""Prepare or audit isolated acceptance identity without provider or research calls."""
import argparse
import json
from pathlib import Path

from dragon.isolated_acceptance import build_identity, validate_manifest, audit_live_isolated_readiness


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "identity", "readiness", "authorize"))
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--commit")
    parser.add_argument("--automation-file", type=Path)
    parser.add_argument("--browser-runtime", type=Path)
    parser.add_argument("--attempt-authorization", type=Path)
    parser.add_argument("--starts-at", help="Owner-approved ISO timestamp with UTC offset")
    parser.add_argument("--expires-at", help="Hard expiration, ISO timestamp with UTC offset")
    parser.add_argument("--provider-timeout-seconds", type=int, default=600)
    parser.add_argument("--authorize-owner-attempt", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    try:
        if args.operation == "prepare":
            if any(value is None for value in (args.commit, args.automation_file, args.browser_runtime)):
                parser.error("prepare requires --commit, --automation-file and --browser-runtime")
            value = build_identity(root, commit=args.commit, automation_file=args.automation_file,
                                   browser_runtime=args.browser_runtime)
            # Validate the destination before exclusively creating immutable authorization.
            from dragon.isolated_acceptance import authoritative_automation_file
            if (not args.manifest.is_absolute() or args.manifest.resolve().is_relative_to(root)
                    or args.manifest.resolve().is_relative_to(authoritative_automation_file().parent.parent)):
                raise ValueError("ISOLATED_MANIFEST_PATH_INVALID")
            args.manifest.parent.mkdir(parents=True, exist_ok=True)
            with args.manifest.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
            value = validate_manifest(root, args.manifest)
            result = {"status": "ISOLATED_IDENTITY_PREPARED", "identity": value,
                      "manifest": str(args.manifest), "provider_calls": 0, "research_actions": 0}
        elif args.operation == "authorize":
            if any(value is None for value in (args.attempt_authorization, args.starts_at, args.expires_at)):
                parser.error("authorize requires --attempt-authorization, --starts-at and --expires-at")
            from dragon.acceptance_window import prepare_authorization
            value = prepare_authorization(root, args.manifest, args.attempt_authorization,
                starts_at=args.starts_at, expires_at=args.expires_at,
                owner_authorized=args.authorize_owner_attempt,
                provider_timeout_seconds=args.provider_timeout_seconds)
            result = {"status": "OWNER_ATTEMPT_AUTHORIZED_NOT_EXECUTED", "authorization": value,
                      "provider_authorized": False, "provider_calls": 0, "research_actions": 0}
        elif args.operation == "identity":
            result = {"status": "PASS", "identity": validate_manifest(root, args.manifest)}
        else:
            result = audit_live_isolated_readiness(root, args.manifest)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("allows_new_trial") is False else 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "BLOCKED", "code": getattr(exc, "code", type(exc).__name__),
                          "detail": str(exc), "provider_calls": 0, "research_actions": 0}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
