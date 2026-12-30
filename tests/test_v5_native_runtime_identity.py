import json

import pytest

from dragon.native_runtime_identity import native_runtime_identity


@pytest.fixture
def package(tmp_path):
    (tmp_path / "codex.exe").write_bytes(b"offline fixture never executed")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/server.exe").write_bytes(b"offline helper")
    (tmp_path / "resources").mkdir()
    (tmp_path / "resources/helper.exe").write_bytes(b"offline resource")
    (tmp_path / "path").mkdir()
    (tmp_path / "path/rg.exe").write_bytes(b"offline search helper")
    (tmp_path / "codex-package.json").write_text(json.dumps(dict(layoutVersion=1, version="0.180.0",
        target="x86_64-pc-windows-msvc", entrypoint="codex.exe", execServer="bin/server.exe",
        resourcesDir="resources", pathDir="path")))
    return tmp_path / "codex.exe"


@pytest.mark.parametrize("member", ["bin/server.exe", "resources/helper.exe", "path/rg.exe", "codex-package.json"])
def test_all_package_helpers_and_metadata_bind_identity(package, member):
    before = native_runtime_identity(package)
    with (package.parent / member).open("ab") as stream:
        stream.write(b" ")
    assert native_runtime_identity(package) != before


def test_missing_declared_helper_rejected(package):
    (package.parent / "bin/server.exe").unlink()
    with pytest.raises(OSError):
        native_runtime_identity(package)


@pytest.mark.parametrize("entry", ["../outside.exe", "C:/outside.exe", "bin\\server.exe", "/outside.exe"])
def test_metadata_cannot_escape(package, entry):
    manifest = package.parent / "codex-package.json"
    value = json.loads(manifest.read_text())
    value["execServer"] = entry
    manifest.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="PATH_INVALID"):
        native_runtime_identity(package)


def test_added_member_alters_identity(package):
    before = native_runtime_identity(package)
    (package.parent / "extra.dll").write_bytes(b"extra")
    assert native_runtime_identity(package) != before


def test_standalone_does_not_claim_helper_coverage(tmp_path):
    binary = tmp_path / "old.exe"
    binary.write_bytes(b"offline")
    assert native_runtime_identity(binary)["package_helpers"] == "NOT_ESTABLISHED"
