"""Offline, byte-preserving DRAGON state export; never resumes a production run.

Standard library only. Archives are private plaintext staging, not encrypted storage.
Restore creates a new, isolated tree and never overlays a checkout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import zipfile


FAMILY = "acceptance/experimental-editions/2026-12-12/001"
SCOPES = ("acceptance", "daily-runs", "editions", "memory", "research", "investigations", "evolution")
DENIED = {".git", ".codex", ".ssh", "__pycache__", ".pytest_cache", "node_modules"}
SECRET_NAMES = {"auth.json", "credentials.json", "cookies.sqlite", "cookies", "id_rsa", "id_ed25519"}
TOKEN = re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}|\bBearer [A-Za-z0-9._~-]{25,}")
SECRET_VALUE = re.compile(rb'"(?:access_token|refresh_token|api_key|client_secret|password)"\s*:\s*"([^"\r\n]{12,})"', re.I)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def safe_name(name: str) -> str:
    """Use the same conservative path policy on Windows and Linux."""
    parts = PurePosixPath(name).parts
    if (not parts or name != "/".join(parts) or "\\" in name or ":" in name
            or name.startswith("/") or any(p in {".", ".."} for p in parts)
            or any(p.lower() in DENIED or p.lower() in SECRET_NAMES
                   or (p.lower().startswith(".env") and p != ".env.example") or p.endswith((" ", "."))
                   or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", p, re.I)
                   or any(ord(c) < 32 for c in p) for p in parts)):
        raise ValueError("UNSAFE_OR_PRIVATE_PATH")
    return name


def local(root: Path, name: str) -> Path:
    name = safe_name(name)
    path = root.joinpath(*PurePosixPath(name).parts)
    current = root
    for part in PurePosixPath(name).parts:
        current = current / part
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise ValueError("LINK_NOT_PORTABLE")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("PATH_ESCAPE")
    return path


def scan(data: bytes) -> None:
    if TOKEN.search(data):
        raise ValueError("POSSIBLE_CREDENTIAL_REQUIRES_LOCAL_REVIEW")
    for match in SECRET_VALUE.finditer(data):
        value = match[1]
        if not (value.startswith((b"$", b"<", b"YOUR_", b"REDACTED", b"example", b"test-"))):
            raise ValueError("POSSIBLE_CREDENTIAL_REQUIRES_LOCAL_REVIEW")


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


def historical_checks(root: Path) -> list[dict]:
    """Verify existing assertions only. New hashes never replace old assertions."""
    base = root / FAMILY
    rows = []

    def check(group: str, path: Path, expected: str, size=None):
        actual = file_hash(path) if path.is_file() else None
        rows.append({"group": group, "path": path.relative_to(root).as_posix(),
                     "expected_sha256": expected, "actual_sha256": actual,
                     "status": "PASS" if actual == expected and
                     (size is None or path.stat().st_size == size) else "FAIL"})

    for suffix in ("", "/revision-02", "/revision-03"):
        folder = root / (FAMILY + suffix)
        for name, record in read(folder / "artifact-manifest.json")["files"].items():
            check("existing_artifact_manifest", local(folder, name),
                  record["sha256"] if isinstance(record, dict) else record,
                  record.get("bytes") if isinstance(record, dict) else None)
    for filename in ("revision-02/original-preview-hashes.json", "revision-03/preservation-baseline.json"):
        for name, expected in read(base / filename).items():
            check(filename, local(base, name), expected)
    baseline = read(base / "baseline.json")
    for group in ("contracts", "protected_files"):
        for name, expected in baseline[group].items():
            check("baseline_" + group, local(root, name), expected)
    for source in read(base / "sources.json")["sources"]:
        original = local(root, source["original_file"])
        check("source_original", original, source["original_file_sha256"])
        check("source_snapshot", local(base, source["snapshot"]), source["snapshot_sha256"])
        if source.get("extracted_text"):
            check("source_text", local(base, source["extracted_text"]), source["extracted_text_sha256"])
        if source.get("original_json_pointer"):
            value = read(original)
            for component in source["original_json_pointer"].lstrip("/").split("/"):
                key = component.replace("~1", "/").replace("~0", "~")
                value = value[int(key)] if isinstance(value, list) else value[key]
            snapshot = read(base / source["snapshot"])
            if value != snapshot:
                raise ValueError("ORIGINAL_POINTER_SNAPSHOT_MISMATCH")
    r3 = base / "revision-03"
    sources = read(r3 / "sources.json")["source_read_attempts"]
    ids = {s["id"] for s in sources}
    for source in sources:
        check("revision03_representation", local(r3, source["snapshot"]), source["local_representation_sha256"])
    for claim in read(r3 / "claims.json")["claims"]:
        if not set(claim["source_ids"]).issubset(ids):
            raise ValueError("CLAIM_SOURCE_MAPPING_MISSING")
    budget = read(r3 / "research-budget.json")
    if not (budget["state"] == "CLOSED" and budget["used_total_queries"] == 6
            and budget["used_read_attempts"] == 18):
        raise ValueError("UNEXPECTED_HISTORICAL_BUDGET")
    if any(row["status"] != "PASS" for row in rows):
        raise ValueError("HISTORICAL_PRESERVATION_FAILED")
    return rows


def profile(name: str, originals: set[str]) -> tuple[str | None, str]:
    if name.startswith(FAMILY + "/") or name in originals:
        return "revision03", "PROTECTED_EXPERIMENTAL_OR_PROVENANCE"
    if name.startswith(("memory/", "research/", "editions/2026/")):
        return "revision03", "REVIEWED_PROJECT_HISTORY"
    if name.startswith("investigations/") and "/CASE-" not in name:
        return "revision03", "CURATED_INVESTIGATION_SEED"
    if name.startswith("evolution/") and "2099-" not in name:
        return "revision03", "PROJECT_EVOLUTION_HISTORY"
    if (name.startswith("daily-runs/2026-") or
            (name.startswith("acceptance/") and not name.startswith(
                ("acceptance/cloud-readiness/", "acceptance/state-portability/")))):
        return "persistent-research", "PROTECTED_TRIAL_OR_ACCEPTANCE_HISTORY"
    return None, "DEFERRED_SYNTHETIC_OR_MACHINE_INVENTORY"


def write_zip(path: Path, root: Path, records: list[dict]) -> None:
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for record in records:
            data = local(root, record["path"]).read_bytes()
            if len(data) != record["bytes"] or digest(data) != record["sha256"]:
                raise ValueError("SOURCE_CHANGED_DURING_EXPORT")
            scan(data)
            info = zipfile.ZipInfo(record["path"], (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)


def prepare(root: Path, output: Path) -> dict:
    root = root.resolve()
    output = output.absolute()
    if output.exists() or not output.resolve().is_relative_to(root / "acceptance" / "state-portability"):
        raise ValueError("OUTPUT_MUST_BE_NEW_PRIVATE_STATE_PORTABILITY_DIRECTORY")
    local(root, output.relative_to(root).as_posix())
    checks = historical_checks(root)
    tracked = set(git(root, "ls-files").splitlines())
    originals = {s["original_file"] for s in read(root / FAMILY / "sources.json")["sources"]}
    records = []
    deferred = []
    for scope in SCOPES:
        for path in sorted((root / scope).rglob("*")):
            name = path.relative_to(root).as_posix()
            if name.startswith("acceptance/state-portability/"):
                continue
            # Reject linked directories too; do not silently omit their contents.
            local(root, name)
            if not path.is_file():
                continue
            selected, classification = profile(name, originals)
            record = {"path": name, "bytes": path.stat().st_size, "sha256": file_hash(path),
                      "profile": selected, "classification": classification,
                      "git_tracked": name in tracked}
            (records if selected else deferred).append(record)
    records.sort(key=lambda r: r["path"])
    # Preserve the whole pre-task source tree's identity, including user edits.
    baseline = {n: file_hash(local(root, n)) for n in sorted(tracked) if local(root, n).is_file()}
    backup = root / "scripts/start_local_searxng.ps1.bak"
    if backup.is_file():
        baseline[backup.relative_to(root).as_posix()] = file_hash(backup)
    output.mkdir(parents=True)
    os.chmod(output, 0o700)
    archives = []
    for label in ("revision03", "persistent-research"):
        selected = [r for r in records if r["profile"] == label]
        path = output / (label + ".zip")
        write_zip(path, root, selected)
        archives.append({"path": path.name, "sha256": file_hash(path), "bytes": path.stat().st_size,
                         "profile": label, "files": len(selected),
                         "uncompressed_bytes": sum(r["bytes"] for r in selected)})
    # Detect changes during the copy. Never acquire the production runtime lock.
    for record in records + deferred:
        if file_hash(local(root, record["path"])) != record["sha256"]:
            raise ValueError("STATE_CHANGED_DURING_EXPORT")
    for name, expected in baseline.items():
        if file_hash(local(root, name)) != expected:
            raise ValueError("SOURCE_CHANGED_DURING_EXPORT")
    (output / "historical-verification.json").write_bytes(encode(checks))
    (output / "deferred-state.json").write_bytes(encode(deferred))
    (output / "preservation-snapshot.json").write_bytes(encode(baseline))
    manifest = {"schema": "dragon-editorial-transfer-v1", "production_status": "PRODUCTION_BLOCKED",
                "production_owner": "WINDOWS", "purpose": "ISOLATED_DEVELOPMENT_RESTORE_ONLY",
                "source_head": git(root, "rev-parse", "HEAD"),
                "source_status": git(root, "status", "--short"),
                "archives": archives, "files": records,
                "sidecars": {p.name: file_hash(p) for p in sorted(output.glob("*.json"))},
                "privacy": {"classification": "PRIVATE_PENDING_EXPLICIT_TRANSFER_AUTHORIZATION",
                            "credential_pattern_scan": "PASS_NOT_A_PROOF_OF_ABSENCE",
                            "redactions": 0, "encryption": "NONE_LOCAL_STAGING_ONLY"},
                "limitations": ["Not a production acceptance or finality receipt",
                                "No publisher-original bytes reconstructed",
                                "Synthetic outputs and machine inventories deferred",
                                "Existing hashes and Windows paths in historical files unchanged",
                                "No production runtime relocation or resume authorized"]}
    data = encode(manifest)
    (output / "transfer-manifest.json").write_bytes(data)
    (output / "transfer-manifest.sha256").write_text(digest(data) + "\n", encoding="ascii")
    return {"status": "PREPARED_LOCAL_ONLY", "manifest_sha256": digest(data), "archives": archives,
            "historical_checks": len(checks), "deferred_files": len(deferred)}


def verify(package: Path, expected: str) -> dict:
    package = package.resolve()
    data = (package / "transfer-manifest.json").read_bytes()
    if digest(data) != expected.lower():
        raise ValueError("MANIFEST_TRUST_ANCHOR_MISMATCH")
    manifest = json.loads(data)
    if (manifest["schema"] != "dragon-editorial-transfer-v1" or
            manifest["production_owner"] != "WINDOWS" or
            manifest["production_status"] != "PRODUCTION_BLOCKED"):
        raise ValueError("INVALID_TRANSFER_CONTRACT")
    for name, sha in manifest["sidecars"].items():
        if len(PurePosixPath(safe_name(name)).parts) != 1 or file_hash(local(package, name)) != sha:
            raise ValueError("SIDECAR_MISMATCH")
    records = {safe_name(r["path"]): r for r in manifest["files"]}
    if len(records) != len(manifest["files"]) or len({n.casefold() for n in records}) != len(records):
        raise ValueError("DUPLICATE_OR_CASE_COLLISION")
    for name, record in records.items():
        if (PurePosixPath(name).parts[0] not in SCOPES
                or record["profile"] not in {"revision03", "persistent-research"}):
            raise ValueError("PAYLOAD_OUTSIDE_EDITORIAL_STATE_SCOPES")
    seen = set()
    for item in manifest["archives"]:
        if len(PurePosixPath(safe_name(item["path"])).parts) != 1:
            raise ValueError("INVALID_ARCHIVE_PATH")
        path = local(package, item["path"])
        if path.stat().st_size != item["bytes"] or file_hash(path) != item["sha256"]:
            raise ValueError("ARCHIVE_HASH_MISMATCH")
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) != item["files"]:
                raise ValueError("ARCHIVE_INVENTORY_MISMATCH")
            for info in infos:
                name = safe_name(info.filename)
                record = records.get(name)
                kind = stat.S_IFMT(info.external_attr >> 16)
                if (name in seen or record is None or record["profile"] != item["profile"]
                        or info.is_dir() or kind not in (0, stat.S_IFREG)
                        or info.file_size != record["bytes"]):
                    raise ValueError("ARCHIVE_MEMBER_INVALID")
                with archive.open(info) as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                if actual != record["sha256"]:
                    raise ValueError("MEMBER_HASH_MISMATCH")
                seen.add(name)
    if seen != set(records):
        raise ValueError("INCOMPLETE_TRANSFER")
    return manifest


def restore(package: Path, expected: str, destination: Path) -> dict:
    manifest = verify(package, expected)
    destination = destination.absolute()
    # Refuse links anywhere in the new tree's ancestry as well as all overlays.
    for parent in (destination, *destination.parents):
        if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()):
            raise ValueError("RESTORE_ANCESTRY_IS_LINK")
        if (parent / ".git").exists():
            raise ValueError("RESTORE_MUST_BE_OUTSIDE_A_CHECKOUT")
    if destination.exists() or destination.resolve().is_relative_to(package.resolve()):
        raise ValueError("RESTORE_REQUIRES_NEW_ISOLATED_DESTINATION")
    destination.mkdir(parents=True, mode=0o700)
    for item in manifest["archives"]:
        path = local(package.resolve(), item["path"])
        # Recheck before extraction in case the package changed after verification.
        if file_hash(path) != item["sha256"]:
            raise ValueError("ARCHIVE_CHANGED_AFTER_VERIFICATION")
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                target = local(destination, info.filename)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("xb") as output:
                    while block := source.read(1024 * 1024):
                        output.write(block)
                os.chmod(target, 0o600)
    for record in manifest["files"]:
        if file_hash(local(destination, record["path"])) != record["sha256"]:
            raise ValueError("RESTORED_FILE_HASH_MISMATCH")
    # This sidecar is separate from the preserved project state.
    receipt = {"status": "RESTORED_ISOLATED_ONLY", "production_status": "PRODUCTION_BLOCKED",
               "production_owner": "WINDOWS", "manifest_sha256": expected,
               "files": len(manifest["files"]), "source_head": manifest["source_head"]}
    (destination / "RESTORE-RECEIPT.json").write_bytes(encode(receipt))
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    prep.add_argument("--output", type=Path, required=True)
    for command in ("verify", "restore"):
        child = commands.add_parser(command)
        child.add_argument("--package", type=Path, required=True)
        child.add_argument("--expected-manifest-sha256", required=True)
        if command == "restore":
            child.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            result = prepare(args.root, args.output)
        elif args.command == "verify":
            manifest = verify(args.package, args.expected_manifest_sha256)
            result = {"status": "VERIFIED_BYTES_ONLY", "files": len(manifest["files"]),
                      "production_status": "PRODUCTION_BLOCKED"}
        else:
            result = restore(args.package, args.expected_manifest_sha256, args.destination)
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        # Do not echo file contents, credential values or provider diagnostics.
        print(json.dumps({"status": "FAILED_NO_TRANSFER", "error_type": type(exc).__name__,
                          "reason": str(exc) if isinstance(exc, ValueError) else "LOCAL_INPUT_OR_IO_ERROR"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
