"""Security and byte-identity checks for the isolated offline transfer boundary."""
from contextlib import nullcontext
from pathlib import Path
import stat
import zipfile

import pytest

from scripts.editorial_state_transfer import (
    digest, encode, file_hash, local, profile, restore, safe_name, scan, verify, write_zip,
)


def package(tmp_path: Path, name="memory/history-used.json", content=b"[\r\n]\r\n"):
    source = tmp_path / "source"
    source.mkdir()
    path = source / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    folder = tmp_path / "package"
    folder.mkdir()
    record = {"path": name, "bytes": len(content), "sha256": digest(content), "profile": "revision03"}
    archive = folder / "revision03.zip"
    write_zip(archive, source, [record])
    manifest = {"schema": "dragon-editorial-transfer-v1", "production_owner": "WINDOWS",
                "production_status": "PRODUCTION_BLOCKED", "source_head": "source-test",
                "sidecars": {}, "files": [record], "archives": [
                    {"path": archive.name, "bytes": archive.stat().st_size,
                     "sha256": file_hash(archive), "files": 1, "profile": "revision03"}]}
    return folder, manifest, source


def seal(folder, manifest):
    payload = encode(manifest)
    (folder / "transfer-manifest.json").write_bytes(payload)
    return digest(payload)


def reseal_archive(folder, manifest):
    archive = folder / manifest["archives"][0]["path"]
    manifest["archives"][0].update(sha256=file_hash(archive), bytes=archive.stat().st_size)
    return seal(folder, manifest)


def test_restore_preserves_crlf_and_never_creates_publication_status(tmp_path):
    folder, manifest, source = package(tmp_path)
    anchor = seal(folder, manifest)
    destination = tmp_path / "restored"
    result = restore(folder, anchor, destination)
    assert (destination / "memory/history-used.json").read_bytes() == b"[\r\n]\r\n"
    assert result["status"] == "RESTORED_ISOLATED_ONLY"
    assert result["production_status"] == "PRODUCTION_BLOCKED"
    assert result["production_owner"] == "WINDOWS"
    assert not (destination / "daily-runs").exists()
    assert not (source / "RESTORE-RECEIPT.json").exists()
    with pytest.raises(ValueError, match="NEW_ISOLATED"):
        restore(folder, anchor, destination)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/windows", "a\\b", "a/../b",
                                      "a//b", ".env", "a/auth.json", "a/.git/config",
                                      "a/CON.txt", "a/trailing.", "a/b\x00c"])
def test_reject_cross_platform_unsafe_paths(name):
    with pytest.raises(ValueError):
        safe_name(name)


def test_reject_wrong_manifest_anchor(tmp_path):
    folder, manifest, _ = package(tmp_path)
    seal(folder, manifest)
    with pytest.raises(ValueError, match="TRUST_ANCHOR"):
        verify(folder, "0" * 64)


def test_corrupted_archive_fails_before_restore_creates_destination(tmp_path):
    folder, manifest, _ = package(tmp_path)
    anchor = seal(folder, manifest)
    with (folder / "revision03.zip").open("ab") as stream:
        stream.write(b"tampered")
    destination = tmp_path / "restore"
    with pytest.raises(ValueError, match="ARCHIVE_HASH"):
        restore(folder, anchor, destination)
    assert not destination.exists()


@pytest.mark.parametrize("kind", ["traversal", "symlink", "extra", "duplicate", "member-hash"])
def test_reject_unsafe_zip_members_even_when_archive_hash_matches(tmp_path, kind):
    folder, manifest, _ = package(tmp_path)
    archive_path = folder / "revision03.zip"
    record = manifest["files"][0]
    with zipfile.ZipFile(archive_path, "w") as archive:
        if kind == "traversal":
            record["path"] = "../escape"
        info = zipfile.ZipInfo(record["path"])
        if kind == "symlink":
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, b"xxxxxx" if kind == "member-hash" else b"[\r\n]\r\n")
        if kind in {"extra", "duplicate"}:
            with pytest.warns(UserWarning) if kind == "duplicate" else nullcontext():
                archive.writestr(record["path"] if kind == "duplicate" else "memory/extra.json", b"x")
    anchor = reseal_archive(folder, manifest)
    with pytest.raises(ValueError):
        verify(folder, anchor)


def test_reject_case_collisions_and_existing_checkout(tmp_path):
    folder, manifest, _ = package(tmp_path)
    manifest["files"].append({**manifest["files"][0], "path": "MEMORY/history-used.json"})
    with pytest.raises(ValueError, match="CASE_COLLISION"):
        verify(folder, seal(folder, manifest))
    manifest["files"].pop()
    anchor = seal(folder, manifest)
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    with pytest.raises(ValueError, match="OUTSIDE_A_CHECKOUT"):
        restore(folder, anchor, checkout / "restored")


def test_deterministic_archives_and_source_drift(tmp_path):
    folder, manifest, source = package(tmp_path)
    second = folder / "second.zip"
    write_zip(second, source, manifest["files"])
    assert second.read_bytes() == (folder / "revision03.zip").read_bytes()
    (source / "memory/history-used.json").write_bytes(b"changed")
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        write_zip(folder / "third.zip", source, manifest["files"])


def test_credentials_are_blocked_without_echoing_secret_values():
    with pytest.raises(ValueError, match="POSSIBLE_CREDENTIAL") as error:
        scan(b'{"access_token":"sensitive-value-1234567890"}')
    assert "sensitive-value" not in str(error.value)
    scan(b'{"access_token_env":"META_WHATSAPP_ACCESS_TOKEN", "access_token":null}')


def test_reject_payload_outside_state_scopes(tmp_path):
    folder, manifest, _ = package(tmp_path, name="scripts/unexpected.py")
    with pytest.raises(ValueError, match="OUTSIDE_EDITORIAL_STATE"):
        verify(folder, seal(folder, manifest))


def test_synthetic_dossiers_and_windows_inventories_are_deferred():
    assert profile("investigations/CASE-ABC/dossier.json", set())[0] is None
    assert profile("editions/2099/03/2099-03-01/edition.md", set())[0] is None
    assert profile("acceptance/cloud-readiness/inventory.json", set())[0] is None
    assert profile("memory/history-used.json", set())[0] == "revision03"
    assert profile("daily-runs/2026-09-14/runs/id/state.json", set())[0] == "persistent-research"


def test_source_symlink_is_rejected(tmp_path):
    target = tmp_path / "target"
    target.write_text("private")
    link = tmp_path / "link"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("OS does not permit unprivileged symlink creation")
    with pytest.raises(ValueError, match="LINK_NOT_PORTABLE"):
        local(tmp_path, "link")
