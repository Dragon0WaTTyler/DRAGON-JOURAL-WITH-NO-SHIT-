"""Shared Poppler discovery and bounded PDF rasterization."""
import os
from pathlib import Path
from shutil import which
import subprocess

DIAGNOSTIC = ("PDF_RASTERIZER_UNAVAILABLE: Install Poppler and put pdftoppm on PATH, "
              "or set DRAGON_PDFTOPPM to its full executable path. "
              "Visual QA requires working PDF rasterization.")


def resolve_pdftoppm():
    configured = os.environ.get("DRAGON_PDFTOPPM")
    if configured is not None:
        path = Path(configured)
        if not path.is_absolute() or not path.is_file():
            raise RuntimeError(DIAGNOSTIC)
        executable = str(path)
    else:
        executable = which("pdftoppm")
        if not executable:
            raise RuntimeError(DIAGNOSTIC)
    try:
        result = subprocess.run([executable, "-v"], capture_output=True, timeout=10, check=True)
        if b"pdftoppm" not in (result.stdout + result.stderr).lower():
            raise ValueError("Unexpected executable")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError(DIAGNOSTIC) from exc
    return executable


def rasterize_pdf(path, prefix, scale=292):
    executable = resolve_pdftoppm()
    try:
        subprocess.run([executable, "-scale-to", str(scale), "-png",
                        str(Path(path).resolve()), str(prefix)],
                       check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(DIAGNOSTIC) from exc
