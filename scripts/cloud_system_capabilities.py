#!/usr/bin/env python3
"""Report missing Debian packages by capability, after Python dependencies exist.

Stdout contains package names only; diagnostics go to stderr. This is a setup
probe, not a replacement for the repository verifier or publication gates.
"""
from __future__ import annotations

import ctypes
import ctypes.util
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def missing_packages() -> list[str]:
    missing: list[str] = []

    def require(package, name, operation):
        try:
            operation()
        except Exception as exc:
            print(f"Missing capability {name}: {exc}", file=sys.stderr)
            if package not in missing:
                missing.append(package)

    def command(name, *args):
        binary = shutil.which(name)
        if binary is None:
            raise RuntimeError(f"{name} unavailable")
        subprocess.run([binary, *args], check=True, capture_output=True, timeout=30)

    def library(name, version_function=None, minimum=0):
        path = ctypes.util.find_library(name)
        if not path:
            raise RuntimeError(f"{name} unavailable")
        lib = ctypes.CDLL(path)
        if version_function and getattr(lib, version_function)() < minimum:
            raise RuntimeError(f"{name} version below {minimum}")

    for package, name, args in (
        ("curl", "curl", ("--version",)),
        ("unzip", "unzip", ("-v",)),
        ("git", "git", ("--version",)),
        ("fontconfig", "fc-list", ()),
        ("default-jre-headless", "java", ("-version",)),
        ("poppler-utils", "pdfinfo", ("-v",)),
        ("poppler-utils", "pdftoppm", ("-v",)),
        ("coreutils", "sha256sum", ("--version",)),
    ):
        require(package, name, lambda name=name, args=args: command(name, *args))
    # WeasyPrint 68 native minimums; the final verifier imports the real backend.
    require("libpango-1.0-0", "Pango >=1.44", lambda: library("pango-1.0", "pango_version", 14400))
    require("libpangoft2-1.0-0", "Pango FT2", lambda: library("pangoft2-1.0"))
    require("libharfbuzz-subset0", "HarfBuzz subset", lambda: library("harfbuzz-subset"))

    from dragon.config import load_mapping
    from dragon.preflight import _font_available
    from dragon.publication import _font_path

    fonts = load_mapping(ROOT / "config/arabic-publishing.yaml")["fonts"]
    require("fonts-noto-core", "configured Arabic font", lambda: _font_available(
        fonts["preferred_families"] + fonts["local_fallback_families"]))

    def compositor_font():
        if _font_path() is None:
            raise RuntimeError("canonical compositor font unavailable")
    require("fonts-dejavu-core", "compositor font", compositor_font)
    return missing


if __name__ == "__main__":
    for package in missing_packages():
        print(package)
