#!/usr/bin/env python3
"""Provider-free dependency checks; never a production readiness certificate."""

from __future__ import annotations

import importlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    from dragon.config import load_local_config, load_mapping
    from dragon.design import load_cover_skill
    from dragon.epubcheck import epubcheck_version
    from dragon.preflight import _font_available, _pdf_runtime
    from dragon.publication import _font_path, _visual_arabic

    checks = []

    def check(name, operation):
        try:
            detail = operation()
            checks.append({"name": name, "status": "PASS", "detail": detail})
        except Exception as exc:
            checks.append({"name": name, "status": "FAIL", "detail": str(exc)})

    def python_runtime():
        if sys.version_info[:2] < (3, 12):
            raise RuntimeError("Python >=3.12 required")
        return sys.version.split()[0]

    def command(name, *args):
        binary = shutil.which(name)
        if not binary:
            raise RuntimeError(f"{name} unavailable")
        result = subprocess.run(
            [binary, *args], capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            raise RuntimeError(f"{name} exited {result.returncode}")
        return (result.stdout + result.stderr).strip().splitlines()[0]

    def font_render():
        from PIL import ImageFont

        path = _font_path()
        if path is None:
            raise RuntimeError("Compositor font missing")
        font = ImageFont.truetype(str(path), 28)
        shaped = _visual_arabic("اختبار العربية واتجاه القراءة")
        if not font.getmask(shaped).getbbox():
            raise RuntimeError("Arabic font produced an empty raster")
        return str(path)

    check("python", python_runtime)
    for module in ("yaml", "jsonschema", "pypdf", "markdown_it", "PIL", "arabic_reshaper", "bidi", "trafilatura", "reportlab", "pytest"):
        check(f"import:{module}", lambda module=module: importlib.import_module(module).__name__)
    check("cover_skill", load_cover_skill)
    arabic = load_mapping(ROOT / "config" / "arabic-publishing.yaml")
    families = arabic["fonts"]["preferred_families"] + arabic["fonts"]["local_fallback_families"]
    check("configured_arabic_font", lambda: _font_available(families))
    check("compositor_font_and_shaping", font_render)
    check("pdf_runtime", _pdf_runtime)
    if os.name != "nt":
        check("weasyprint_native", lambda: importlib.import_module("weasyprint").__version__)
    check("epubcheck", lambda: epubcheck_version(ROOT))
    check("git", lambda: command("git", "--version"))
    check("poppler:pdfinfo", lambda: command("pdfinfo", "-v"))
    check("poppler:pdftoppm", lambda: command("pdftoppm", "-v"))
    config = load_local_config(ROOT)
    failed = any(item["status"] == "FAIL" for item in checks)
    report = {
        "status": "FAIL" if failed else "PASS",
        "scope": "DEPENDENCY_CHECKS_ONLY",
        "platform": sys.platform,
        "cloud_execution": "NOT_VALIDATED",
        "production_status": "BLOCKED",
        "production_policy": {
            "expected_branch": config["preflight"]["expected_branch"],
            "ai_integration_test_status": config["providers"]["ai"]["integration_test_status"],
            "archive_enabled": config["providers"]["github_archive"]["enabled"],
            "whatsapp_enabled": config["providers"]["whatsapp"]["enabled"],
        },
        "weasyprint_package_version": version("weasyprint"),
        "checks": checks,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
