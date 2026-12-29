"""Offline artwork provider boundary. No network or command execution."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import hashlib
import json
from pathlib import Path
from typing import Protocol

from dragon.publication import build_hero_art_png
from dragon.providers import ProviderError


@dataclass(frozen=True)
class ArtworkResult:
    path: Path
    provider_mode: str = "NONE"
    generated_by: str = "dragon-deterministic-graphic"
    license_use_notes: str = "DRAGON-generated text-free fallback art; not documentary evidence."
    receipt: dict | None = None
    inputs: tuple[Path, ...] = ()


class ArtworkProvider(Protocol):
    def prepare(self, brief: dict, destination: Path, handoff_dir: Path) -> ArtworkResult: ...


@dataclass(frozen=True)
class DeterministicArtworkProvider:
    def prepare(self, brief: dict, destination: Path, handoff_dir: Path) -> ArtworkResult:
        path = build_hero_art_png(destination, brief["source_story_key"], brief["mode"], brief["composition_variant"])
        return ArtworkResult(path)


@dataclass(frozen=True)
class PreparedLocalArtworkProvider:
    """Consume an operator-supplied result for this brief; never generate art."""

    def prepare(self, brief: dict, destination: Path, handoff_dir: Path) -> ArtworkResult:
        from PIL import Image

        receipt_path = handoff_dir / "artwork-result.json"
        image_path = handoff_dir / "artwork.png"
        try:
            # Fixed filenames and containment prevent remote/escaped asset loading.
            for path in (receipt_path, image_path):
                path.resolve().relative_to(handoff_dir.resolve())
                if path.is_symlink():
                    raise ValueError("symlinked artwork input")
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            if (
                not isinstance(receipt, dict) or receipt.get("schema_version") != 1
                or receipt.get("brief_hash") != brief["brief_hash"]
                or receipt.get("skill_sha256") != brief["skill"]["sha256"]
                or receipt.get("path") != "artwork.png"
                or receipt.get("contains_reader_text") is not False
                or receipt.get("documentary_evidence") is not False
                or any(not isinstance(receipt.get(key), str) or not receipt[key].strip()
                       for key in ("provider", "model", "authorization_reference", "license_use_notes"))
            ):
                raise ValueError("incomplete or mismatched artwork receipt")
            payload = image_path.read_bytes()
            if hashlib.sha256(payload).hexdigest() != receipt.get("sha256"):
                raise ValueError("artwork hash mismatch")
            with Image.open(BytesIO(payload)) as image:
                if image.format != "PNG" or image.width < 643 or image.height < 285:
                    raise ValueError("artwork must be a PNG of at least 643 x 285")
                image.verify()
            with Image.open(BytesIO(payload)) as image:
                image.load()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ProviderError("COVER_ARTWORK_INVALID", str(exc)) from exc
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)
        return ArtworkResult(
            destination, provider_mode="PREPARED_LOCAL",
            generated_by=f"{receipt['provider']}:{receipt['model']}",
            license_use_notes=receipt["license_use_notes"], receipt=receipt,
            inputs=(receipt_path, image_path),
        )


def artwork_provider_from_config(config: dict) -> ArtworkProvider:
    providers = config.get("providers", {})
    value = providers.get("artwork", {"type": "none"}) if isinstance(providers, dict) else None
    if value == {"type": "none"}:
        return DeterministicArtworkProvider()
    if value == {"type": "prepared-local"}:
        return PreparedLocalArtworkProvider()
    raise ProviderError("COVER_ARTWORK_CONFIGURATION_INVALID", "supported artwork types: none, prepared-local")
