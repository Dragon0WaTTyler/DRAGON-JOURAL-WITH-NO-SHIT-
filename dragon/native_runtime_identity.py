"""Bind the complete native package without executing any package member."""
import json
from pathlib import Path, PurePosixPath
import stat

from dragon.state import sha256_file


def _plain(path):
    info = path.lstat()
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024):
        raise ValueError("NATIVE_PACKAGE_LINK_FORBIDDEN")


def native_runtime_identity(executable):
    executable = Path(executable)
    _plain(executable)
    executable = executable.resolve(strict=True)
    root = executable.parent
    manifest = root / "codex-package.json"
    if not manifest.exists():
        return {"kind": "STANDALONE_EXECUTABLE_ONLY", "executable": str(executable),
                "sha256": sha256_file(executable), "package_helpers": "NOT_ESTABLISHED"}
    _plain(manifest)
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    if (not isinstance(metadata, dict) or metadata.get("layoutVersion") != 1
            or metadata.get("target") != "x86_64-pc-windows-msvc"
            or not isinstance(metadata.get("version"), str)):
        raise ValueError("NATIVE_PACKAGE_METADATA_INVALID")
    for key, directory in (("entrypoint", False), ("execServer", False),
                           ("resourcesDir", True), ("pathDir", True)):
        value = metadata.get(key)
        if (not isinstance(value, str) or not value or "\\" in value or ":" in value
                or PurePosixPath(value).is_absolute() or ".." in PurePosixPath(value).parts):
            raise ValueError("NATIVE_PACKAGE_PATH_INVALID")
        path = root / value
        _plain(path)
        if not path.resolve(strict=True).is_relative_to(root) or (not path.is_dir() if directory else not path.is_file()):
            raise ValueError("NATIVE_PACKAGE_MEMBER_INVALID")
    if (root / metadata["entrypoint"]).resolve() != executable:
        raise ValueError("NATIVE_PACKAGE_ENTRYPOINT_MISMATCH")
    inventory = {}
    for path in sorted(root.rglob("*")):
        _plain(path)
        if not path.resolve().is_relative_to(root):
            raise ValueError("NATIVE_PACKAGE_ESCAPE")
        if path.is_file():
            inventory[path.relative_to(root).as_posix()] = sha256_file(path)
    return {"kind": "COMPLETE_INSTALLED_PACKAGE", "root": str(root),
            "metadata": metadata, "members": inventory,
            "provenance": "INSTALLATION_HASH_BINDING_NOT_REPRODUCIBLE_BUILD_ATTESTATION"}
