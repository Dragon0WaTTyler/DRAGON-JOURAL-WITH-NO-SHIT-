"""Prepare an offline Revision 03 subset and use the installed Fernet API.

No networking, key output, custom cryptography, production state or dependency install.
Run from the source repository; encrypted state belongs in a separate repository.
"""
from __future__ import annotations

import argparse
import getpass
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import warnings
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.editorial_state_transfer import (
    FAMILY, digest, encode, file_hash, git, historical_checks, local, read,
    restore, scan, verify, write_zip,
)

PARENT_SHA = "5039ac15b67fa1eb1f8a8256dd64aa3520970199aef0161a895d24b37d1b0067"
ENVELOPE_NAMES = {"revision03.zip", "transfer-manifest.json", "privacy-review.json", "historical-verification.json"}
MAX_ENVELOPE = 64 * 1024 * 1024


def fernet_type():
    # Optional pre-existing capability. Never install a missing dependency.
    from cryptography.fernet import Fernet
    return Fernet


def outside_checkout(path: Path) -> Path:
    path = path.absolute()
    for parent in (path, *path.parents):
        if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()):
            raise ValueError("LINKED_PRIVATE_PATH")
        if (parent / ".git").exists():
            raise ValueError("PRIVATE_PATH_MUST_BE_OUTSIDE_GIT")
    return path


def keygen(directory: Path) -> Path:
    directory = outside_checkout(directory)
    if directory.exists():
        raise ValueError("KEY_DIRECTORY_MUST_BE_NEW")
    directory.mkdir(parents=True, mode=0o700)
    if os.name == "nt":
        # Restrict access before writing key bytes. Use native Windows ACLs.
        sid = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value"],
            check=True, capture_output=True, text=True).stdout.strip()
        if not re.fullmatch(r"S-1-[0-9-]+", sid):
            raise ValueError("WINDOWS_IDENTITY_UNAVAILABLE")
        subprocess.run(["icacls", str(directory), "/inheritance:r", "/grant:r",
                        f"*{sid}:(OI)(CI)F"], check=True, capture_output=True)
    key_path = directory / "transfer01.key"
    with key_path.open("xb") as stream:
        stream.write(fernet_type().generate_key())
    if os.name != "nt":
        os.chmod(key_path, 0o600)
    return key_path


def read_key(path: Path) -> bytes:
    path = outside_checkout(path)
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise ValueError("KEY_FILE_PERMISSIONS_TOO_BROAD")
    return path.read_bytes().strip()


def subset_names(root: Path) -> set[str]:
    base = root / FAMILY
    names = {p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file()}
    names.update(s["original_file"] for s in read(base / "sources.json")["sources"])
    names.update(("memory/history-used.json", "memory/literature-used.json"))
    if len(names) != 117:
        raise ValueError("REVIEWED_TRANSFER01_INVENTORY_CHANGED")
    return names


def privacy_review(root: Path, names: set[str]) -> dict:
    public_email_files = {
        FAMILY + "/revision-03/evidence/S02.txt",
        FAMILY + "/revision-03/evidence/r2.json",
    }
    public_emails = []
    for name in sorted(names):
        data = local(root, name).read_bytes()
        scan(data)
        for pattern in (
            rb"eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}",
            rb"https?://[^\s\"/]+:[^\s\"/@]+@",
            rb"[?&](?:access_token|api_key|auth_token|password|secret|token)=[^&\s\"<>]{8,}",
            rb"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?!/)",
        ):
            if re.search(pattern, data, re.I):
                raise ValueError("PRIVACY_REVIEW_REQUIRES_MANUAL_REASSESSMENT")
        emails = re.findall(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", data)
        if emails:
            if name not in public_email_files or len(emails) != 1:
                raise ValueError("UNREVIEWED_CONTACT_INFORMATION")
            public_emails.append({"path": name, "count": 1,
                                  "classification": "PUBLISHED_PAPER_CORRESPONDENCE_CONTACT"})
    return {
        "status": "REVIEWED_FOR_TRANSFER01_ONLY", "original_files": len(names),
        "credential_patterns": "NO_MATCH", "private_personal_records_identified": 0,
        "absolute_windows_paths": 0, "redactions": 0,
        "public_contact_information": public_emails,
        "excluded": ["credentials and authentication caches", "key material", "personal home files",
                     "machine secret configuration", "unrelated publications and research",
                     "other topic memory and publication ledger", "other trial/acceptance histories",
                     "synthetic state", "source code and installed tools"],
        "whole_file_dependency": "Three original research artifacts retain all original observations because inherited whole-file hashes require their exact bytes. No unrelated standalone files are added.",
        "limits": "Pattern scanning is not proof of absence. The two email occurrences were inspected in context and are published scientific correspondence, not private personal data. Original contents remain encrypted in transit and at rest in candidate Git storage.",
    }


def build_subset(root: Path, parent: Path, output: Path) -> dict:
    root = root.resolve()
    parent = parent.resolve()
    output = output.absolute()
    if output.exists() or not output.resolve().is_relative_to(root / "acceptance/state-portability"):
        raise ValueError("SUBSET_OUTPUT_MUST_BE_NEW_IGNORED_DIRECTORY")
    local(root, output.relative_to(root).as_posix())
    previous = verify(parent, PARENT_SHA)
    names = subset_names(root)
    indexed = {r["path"]: r for r in previous["files"]}
    records = []
    for name in sorted(names):
        old = indexed[name]
        if file_hash(local(root, name)) != old["sha256"]:
            raise ValueError("ORIGINAL_DIFFERS_FROM_PRESERVED_PACKAGE")
        records.append({**old, "profile": "revision03",
                        "classification": "PROTECTED_TRANSFER01_PROVENANCE_CLOSURE"})
    privacy = privacy_review(root, names)
    checks = historical_checks(root)
    selected_checks = [c for c in checks if c["path"] in names]
    output.mkdir(parents=True, mode=0o700)
    write_zip(output / "revision03.zip", root, records)
    (output / "privacy-review.json").write_bytes(encode(privacy))
    (output / "historical-verification.json").write_bytes(encode({
        "scope": "TRANSFER01_INCLUDED_RECORDS", "checks": selected_checks,
        "windows_complete_baseline_assertions": len(checks),
        "not_included": "Historical preservation assertions about unrelated editions and source code remain in the parent package. They are not restorable dependencies or a Cloud acceptance claim.",
    }))
    archive = output / "revision03.zip"
    manifest = {
        "schema": "dragon-editorial-transfer-v1", "transfer_id": "TRANSFER-01",
        "production_owner": "WINDOWS", "production_status": "PRODUCTION_BLOCKED",
        "purpose": "ISOLATED_DEVELOPMENT_RESTORE_ONLY", "source_head": git(root, "rev-parse", "HEAD"),
        "parent_manifest_sha256": PARENT_SHA, "files": records,
        "archives": [{"path": archive.name, "sha256": file_hash(archive), "bytes": archive.stat().st_size,
                      "files": len(records), "profile": "revision03",
                      "uncompressed_bytes": sum(r["bytes"] for r in records)}],
        "sidecars": {n: file_hash(output / n) for n in ("privacy-review.json", "historical-verification.json")},
        "external_source_reference": "Source remains in the existing DRAGON repository. The original baseline binds source/config hashes; those code files are not copied into state storage.",
    }
    payload = encode(manifest)
    (output / "transfer-manifest.json").write_bytes(payload)
    verify(output, digest(payload))
    if file_hash(parent / "transfer-manifest.json") != PARENT_SHA:
        raise ValueError("PARENT_MANIFEST_CHANGED")
    return manifest


def bundle_bytes(package: Path, expected_manifest: str) -> bytes:
    verify(package, expected_manifest)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(ENVELOPE_NAMES):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            archive.writestr(info, (package / name).read_bytes())
    payload = stream.getvalue()
    if len(payload) > MAX_ENVELOPE:
        raise ValueError("FERNET_PACKAGE_EXCEEDS_BOUNDED_MEMORY_PROFILE")
    return payload


def seal(package: Path, expected_manifest: str, key_path: Path, output: Path) -> dict:
    key = read_key(key_path)
    output = output.absolute()
    if output.exists() or not output.parent.is_dir():
        raise ValueError("CIPHERTEXT_OUTPUT_MUST_BE_NEW")
    payload = bundle_bytes(package, expected_manifest)
    cipher = fernet_type()(key).encrypt(payload)
    # Test authenticated decryption before writing an upload candidate.
    if fernet_type()(key).decrypt(cipher) != payload:
        raise ValueError("LOCAL_DECRYPTION_VERIFICATION_FAILED")
    with output.open("xb") as stream:
        stream.write(cipher)
    return {"transfer_id": "TRANSFER-01", "ciphertext_bytes": len(cipher),
            "ciphertext_sha256": digest(cipher), "bundle_bytes": len(payload),
            "bundle_sha256": digest(payload), "manifest_sha256": expected_manifest,
            "encryption": "cryptography.fernet.Fernet", "local_decryption": "PASS",
            "production_owner": "WINDOWS", "production_status": "PRODUCTION_BLOCKED"}


def decrypt_restore(cipher_path: Path, expected_cipher: str, key: bytes,
                    expected_manifest: str, destination: Path) -> dict:
    destination = outside_checkout(destination)
    if destination.exists():
        raise ValueError("RESTORE_DESTINATION_MUST_BE_NEW")
    if cipher_path.stat().st_size > MAX_ENVELOPE * 2:
        raise ValueError("CIPHERTEXT_TOO_LARGE")
    cipher = cipher_path.read_bytes()
    if digest(cipher) != expected_cipher:
        raise ValueError("CIPHERTEXT_TRUST_ANCHOR_MISMATCH")
    # Fernet authenticates the entire message before releasing plaintext.
    payload = fernet_type()(key).decrypt(cipher)
    if len(payload) > MAX_ENVELOPE:
        raise ValueError("DECRYPTED_ENVELOPE_TOO_LARGE")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        infos = archive.infolist()
        if len(infos) != len(ENVELOPE_NAMES) or {i.filename for i in infos} != ENVELOPE_NAMES:
            raise ValueError("ENVELOPE_INVENTORY_INVALID")
        if any(i.is_dir() or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG)
               for i in infos) or sum(i.file_size for i in infos) > MAX_ENVELOPE:
            raise ValueError("ENVELOPE_MEMBER_INVALID")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="dragon-decrypted-", dir=destination.parent) as staging:
            staging_path = Path(staging)
            for info in infos:
                target = local(staging_path, info.filename)
                with target.open("xb") as stream:
                    stream.write(archive.read(info))
                os.chmod(target, 0o600)
            return restore(staging_path, expected_manifest, destination)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    key = commands.add_parser("keygen")
    key.add_argument("--directory", type=Path, required=True)
    subset = commands.add_parser("subset")
    subset.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    subset.add_argument("--parent-package", type=Path, required=True)
    subset.add_argument("--output", type=Path, required=True)
    enc = commands.add_parser("seal")
    enc.add_argument("--package", type=Path, required=True)
    enc.add_argument("--manifest-sha256", required=True)
    enc.add_argument("--key-file", type=Path, required=True)
    enc.add_argument("--output", type=Path, required=True)
    dec = commands.add_parser("restore")
    dec.add_argument("--ciphertext", type=Path, required=True)
    dec.add_argument("--ciphertext-sha256", required=True)
    dec.add_argument("--manifest-sha256", required=True)
    keys = dec.add_mutually_exclusive_group(required=True)
    keys.add_argument("--key-file", type=Path)
    keys.add_argument("--key-env")
    keys.add_argument("--key-interactive", action="store_true")
    dec.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "keygen":
            keygen(args.directory)
            result = {"status": "KEY_CREATED_OUTSIDE_GIT_VALUE_NEVER_PRINTED"}
        elif args.command == "subset":
            m = build_subset(args.root, args.parent_package, args.output)
            result = {"files": len(m["files"]), "manifest_sha256": file_hash(args.output / "transfer-manifest.json"),
                      "archives": m["archives"]}
        elif args.command == "seal":
            result = seal(args.package, args.manifest_sha256, args.key_file, args.output)
        else:
            if args.key_file:
                key = read_key(args.key_file)
            elif args.key_env:
                key = os.environ.pop(args.key_env).encode("ascii")
            else:
                if not sys.stdin.isatty():
                    raise ValueError("HIDDEN_KEY_ENTRY_REQUIRES_PRIVATE_TERMINAL")
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    key = getpass.getpass("Decryption key (hidden terminal input): ").encode("ascii")
            result = decrypt_restore(args.ciphertext, args.ciphertext_sha256, key,
                                     args.manifest_sha256, args.destination)
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        # Library exceptions must never echo keys, plaintext or secret environment values.
        print(json.dumps({"status": "BLOCKED_NO_UPLOAD", "error_type": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
