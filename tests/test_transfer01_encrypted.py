"""Authenticate before extraction; retain the existing isolated restoration guard."""
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

import pytest

fernet_module = pytest.importorskip("cryptography.fernet")
from scripts.editorial_state_transfer import digest, encode, file_hash, write_zip
from scripts.transfer01_encrypted import (
    ENVELOPE_NAMES, bundle_bytes, decrypt_restore, keygen, outside_checkout, privacy_review, seal,
)


def fixture(tmp_path):
    source = tmp_path / "source"
    (source / "memory").mkdir(parents=True)
    (source / "memory/history-used.json").write_bytes(b"[\r\n]\r\n")
    package = tmp_path / "package"
    package.mkdir()
    rec = {"path": "memory/history-used.json", "sha256": digest(b"[\r\n]\r\n"),
           "bytes": 6, "profile": "revision03"}
    write_zip(package / "revision03.zip", source, [rec])
    for name in ("privacy-review.json", "historical-verification.json"):
        (package / name).write_bytes(b"{}\n")
    archive = package / "revision03.zip"
    manifest = {"schema": "dragon-editorial-transfer-v1", "production_owner": "WINDOWS",
                "production_status": "PRODUCTION_BLOCKED", "source_head": "test",
                "sidecars": {n: file_hash(package / n) for n in ENVELOPE_NAMES if n.endswith('.json') and n != 'transfer-manifest.json'},
                "files": [rec], "archives": [{"path": archive.name, "bytes": archive.stat().st_size,
                    "sha256": file_hash(archive), "files": 1, "profile": "revision03"}]}
    (package / "transfer-manifest.json").write_bytes(encode(manifest))
    key_path = keygen(tmp_path / "keys")
    return package, file_hash(package / "transfer-manifest.json"), key_path


def test_authenticated_real_api_roundtrip_and_randomized_ciphertext(tmp_path):
    package, anchor, key_path = fixture(tmp_path)
    first = tmp_path / "first.fernet"
    second = tmp_path / "second.fernet"
    receipt = seal(package, anchor, key_path, first)
    receipt2 = seal(package, anchor, key_path, second)
    assert receipt["bundle_sha256"] == receipt2["bundle_sha256"]
    assert first.read_bytes() != second.read_bytes()
    destination = tmp_path / "restored"
    result = decrypt_restore(first, file_hash(first), key_path.read_bytes(), anchor, destination)
    assert result["production_status"] == "PRODUCTION_BLOCKED"
    assert (destination / "memory/history-used.json").read_bytes() == b"[\r\n]\r\n"
    assert key_path.read_bytes() not in first.read_bytes()
    assert key_path.read_bytes().decode() not in str(receipt)


@pytest.mark.parametrize("failure", ["wrong-key", "tamper", "wrong-cipher-hash", "wrong-manifest"])
def test_authentication_failures_never_create_restore_destination(tmp_path, failure):
    package, anchor, key_path = fixture(tmp_path)
    cipher = tmp_path / "data.fernet"
    seal(package, anchor, key_path, cipher)
    key = key_path.read_bytes()
    expected = file_hash(cipher)
    if failure == "wrong-key":
        key = fernet_module.Fernet.generate_key()
    if failure == "tamper":
        token = bytearray(cipher.read_bytes())
        token[len(token) // 2] ^= 1
        cipher.write_bytes(bytes(token))
        expected = file_hash(cipher)  # A matching untrusted hash cannot replace authentication.
    if failure == "wrong-cipher-hash":
        expected = "0" * 64
    if failure == "wrong-manifest":
        anchor = "0" * 64
    destination = tmp_path / "restore"
    with pytest.raises((ValueError, fernet_module.InvalidToken)):
        decrypt_restore(cipher, expected, key, anchor, destination)
    assert not destination.exists()


def test_key_cannot_be_created_inside_a_git_checkout(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    with pytest.raises(ValueError, match="OUTSIDE_GIT"):
        keygen(repo / "private")


def test_malformed_authenticated_envelope_is_rejected(tmp_path):
    package, anchor, key_path = fixture(tmp_path)
    import io
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("../escape", b"private")
    cipher = tmp_path / "bad.fernet"
    cipher.write_bytes(fernet_module.Fernet(key_path.read_bytes()).encrypt(data.getvalue()))
    with pytest.raises(ValueError, match="ENVELOPE_INVENTORY"):
        decrypt_restore(cipher, file_hash(cipher), key_path.read_bytes(), anchor, tmp_path / "restore")
    assert not (tmp_path / "escape").exists()


def test_authenticated_envelope_link_is_rejected(tmp_path):
    package, anchor, key_path = fixture(tmp_path)
    import io
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name in ENVELOPE_NAMES:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, b"target")
    cipher = tmp_path / "bad.fernet"
    cipher.write_bytes(fernet_module.Fernet(key_path.read_bytes()).encrypt(data.getvalue()))
    with pytest.raises(ValueError, match="ENVELOPE_MEMBER"):
        decrypt_restore(cipher, file_hash(cipher), key_path.read_bytes(), anchor, tmp_path / "restore")


def test_decrypted_envelope_is_deterministic_and_key_free(tmp_path):
    package, anchor, key_path = fixture(tmp_path)
    first = bundle_bytes(package, anchor)
    assert first == bundle_bytes(package, anchor)
    assert key_path.read_bytes() not in first


def test_hidden_key_entry_refuses_noninteractive_tool_session(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/transfer01_encrypted.py"
    result = subprocess.run([sys.executable, str(script), "restore", "--ciphertext", "unused",
        "--ciphertext-sha256", "0" * 64, "--manifest-sha256", "0" * 64,
        "--key-interactive", "--destination", str(tmp_path / "out")],
        input="", text=True, capture_output=True)
    assert result.returncode == 1
    assert '"status": "BLOCKED_NO_UPLOAD"' in result.stdout
    assert "Decryption key" not in result.stdout + result.stderr


def test_hidden_key_entry_never_falls_back_to_echoed_input(tmp_path, monkeypatch, capsys):
    import warnings
    from scripts import transfer01_encrypted as module
    monkeypatch.setattr(module.sys.stdin, "isatty", lambda: True)
    def unavailable(*args, **kwargs):
        warnings.warn("hidden input unavailable", module.getpass.GetPassWarning)
        raise AssertionError("must not proceed to echoed input")
    monkeypatch.setattr(module.getpass, "getpass", unavailable)
    monkeypatch.setattr(module.sys, "argv", ["transfer01_encrypted.py", "restore",
        "--ciphertext", "unused", "--ciphertext-sha256", "0" * 64,
        "--manifest-sha256", "0" * 64, "--key-interactive", "--destination", str(tmp_path / "out")])
    assert module.main() == 1
    assert '"error_type": "GetPassWarning"' in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("data", [b'private-person@example.test', b'C:\\Users\\person\\secret.txt',
    b'https://example.test/?access_token=not-a-real-example-token-value'])
def test_unreviewed_contact_machine_path_and_token_url_block_export(tmp_path, data):
    (tmp_path / "record.txt").write_bytes(data)
    with pytest.raises(ValueError):
        privacy_review(tmp_path, {"record.txt"})
