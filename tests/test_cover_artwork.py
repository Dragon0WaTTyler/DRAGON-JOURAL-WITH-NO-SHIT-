"""Synthetic offline artwork handoff through the existing canonical stages."""

import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw
import pytest

from dragon.artwork import artwork_provider_from_config, PreparedLocalArtworkProvider
from dragon.assets import validate_asset_manifest
from dragon.design import build_artwork_request, build_cover_brief, build_layout_plan, validate_cover_brief
from dragon.epubcheck import run_epubcheck
from dragon.pipeline import build_stage_definitions
from dragon.providers import ProviderError, SyntheticEditorialProvider
from dragon.recovery import RecoveryEngine, RecoveryPolicy
from dragon.publication import build_epub, build_html, render_pdf, validate_epub, validate_pdf
from dragon.stages import StageContext, StageFailure
from dragon.state import atomic_write_json, sha256_file


DATE = "2099-12-13"
ROOT = Path(__file__).resolve().parents[1]


def article() -> dict:
    return {
        "id": "fixture", "section_id": "front", "section": "الواجهة", "status": "ACTIVE",
        "story_key": "synthetic-artwork", "headline": "العربية تقرأ بوضوح\nهل يعمل DRAGON؟",
        "standfirst": "هذه مادة اصطناعية للتدقيق في الغلاف، وليست أخبارا حقيقية.",
        "byline": "تحرير: DRAGON", "body": ["نص عربي اصطناعي لفحص سلامة القراءة واتجاه النص. " * 30],
        "source_urls": ["https://example.org/synthetic"], "source_ids": ["fixture-source"],
    }


def setup_stages(tmp_path: Path, kind: str = "prepared-local"):
    context = StageContext(tmp_path, DATE, tmp_path / "run", tmp_path / "edition", 1)
    atomic_write_json(tmp_path / "config/local-automation.yaml", {"providers": {"artwork": {"type": kind}}})
    atomic_write_json(context.edition_dir / "articles.json", {"articles": [article()]})
    atomic_write_json(context.edition_dir / "edition-plan.json", {"front_page_article_ids": ["fixture"]})
    atomic_write_json(context.run_dir / "evidence/claim-graph.json", {"claims": []})
    stages = {item.name: item for item in build_stage_definitions(SyntheticEditorialProvider(), synthetic=True)}
    result = stages["cover_direction"].runner(context)
    brief = json.loads(result.outputs[0].read_text(encoding="utf-8"))
    return context, stages, brief, result


def supply_artwork(handoff: Path, brief: dict) -> dict:
    # Clearly synthetic shape art. No generation service or source photograph.
    image = Image.new("RGB", (900, 500), "#F2F1EC")
    ImageDraw.Draw(image).ellipse((240, 50, 660, 450), outline="#0B0B0B", width=20)
    image.save(handoff / "artwork.png")
    image.close()
    receipt = {
        "schema_version": 1, "brief_hash": brief["brief_hash"],
        "skill_sha256": brief["skill"]["sha256"], "path": "artwork.png",
        "sha256": sha256_file(handoff / "artwork.png"),
        "provider": "synthetic-fixture", "model": "local-shapes",
        "authorization_reference": "synthetic-test-only-no-provider-execution",
        "license_use_notes": "Synthetic test shapes only; no documentary evidence.",
        "contains_reader_text": False, "documentary_evidence": False,
    }
    atomic_write_json(handoff / "artwork-result.json", receipt)
    return receipt


def test_request_contains_complete_skill_and_supported_satire_only() -> None:
    lead = article()
    lead["cover_actors"] = [{"id": "test-actor", "name": "شخصية اصطناعية", "evidence_ids": ["C1"]},
                            {"id": "unsupported-actor", "name": "غير مسند", "evidence_ids": ["NO"]}]
    lead["cover_concept"] = {
        "metaphor": "مفارقة اصطناعية",
        "documented_contradiction": {"text": "تناقض اصطناعي موثق", "evidence_ids": ["C1"]},
        "evidence_prop": {"label": "إيصال اصطناعي", "evidence_ids": ["C1"]},
    }
    brief = build_cover_brief(DATE, lead, [], synthetic=True, claim_graph={
        "claims": [{"claim_id": "C1", "article_id": "fixture", "assessment": "SUPPORTED"}],
    })
    request = build_artwork_request(brief)
    assert request["execution_policy"] == "PREPARE_ONLY"
    assert request["brief"] == brief
    assert request["instructions"] == (ROOT / "design/skills/alousbou.cover.v2.md").read_text(encoding="utf-8")
    assert hashlib.sha256(request["instructions"].encode()).hexdigest() == brief["skill"]["sha256"]
    assert all(value in request["prompt"] for value in ("شخصية اصطناعية", "تناقض اصطناعي موثق", "إيصال اصطناعي", "C1"))
    assert "unsupported-actor" not in request["prompt"]
    assert request["human_review"]["status"] == "REQUIRED"
    brief["visual"]["metaphor"] = "changed"
    with pytest.raises(ValueError, match="IDENTITY_INVALID"):
        build_artwork_request(brief)


def test_prepared_artwork_flows_through_existing_stages_and_all_formats(tmp_path: Path, monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("provider/network/process execution is forbidden in artwork stages")

    with monkeypatch.context() as guard:
        guard.setattr("subprocess.Popen", forbidden)
        guard.setattr("socket.create_connection", forbidden)
        guard.setattr(SyntheticEditorialProvider, "research", forbidden)
        guard.setattr(SyntheticEditorialProvider, "articles", forbidden)
        context, stages, brief, direction_result = setup_stages(tmp_path)
        handoff = context.run_dir / "cover"
        receipt = supply_artwork(handoff, brief)
        result = stages["cover"].runner(context)
    assert handoff / "artwork-request.json" in direction_result.outputs
    assert {handoff / "artwork-result.json", handoff / "artwork.png",
            tmp_path / "config/local-automation.yaml"} <= set(result.inputs)
    final = json.loads((context.edition_dir / "cover-brief.json").read_text(encoding="utf-8"))
    assert final["brief_hash"] == brief["brief_hash"]
    assert final["hero_art"]["receipt"] == receipt
    assert final["cover_status"] == "COVER_GENERATED"
    assert final["qa"]["human_review"]["status"] == "REQUIRED"
    assert validate_cover_brief(final, {"fixture"}, final=True) == []
    final["hero_art"]["receipt"]["sha256"] = "tampered"
    assert "COVER_PREPARED_ARTWORK_PROVENANCE_INVALID" in validate_cover_brief(final, {"fixture"}, final=True)
    hero = context.edition_dir / "assets/hero-art.png"
    cover = context.edition_dir / "assets/cover.png"
    assert hero.read_bytes() == (handoff / "artwork.png").read_bytes()
    manifest = json.loads((context.edition_dir / "assets-manifest.json").read_text(encoding="utf-8"))
    assert validate_asset_manifest(manifest, context.edition_dir) == []
    assert all(item["classification"] == "AI_EDITORIAL_ART" and item["ai_generated"] is True
               and item["documentary_evidence"] is False for item in manifest["assets"])
    layout = build_layout_plan([article()], brief)
    html = build_html(context.edition_dir, DATE, [article()], mode="synthetic", layout_plan=layout)
    pdf = render_pdf(html, context.edition_dir / "fixture.pdf")
    report = validate_pdf(pdf, canonical_cover=cover, expected_source_urls=tuple(article()["source_urls"]))
    assert report["status"] == "PASS", report
    epub = build_epub(context.edition_dir / "fixture.epub", DATE, [article()], cover, mode="synthetic")
    assert validate_epub(epub, canonical_cover=cover)["status"] == "PASS"
    if os.environ.get("DRAGON_CLOUD_EPUBCHECK") == "1":
        epubcheck = run_epubcheck(ROOT, epub, tmp_path / "epubcheck-raw.json")
        assert epubcheck["status"] == "PASS", epubcheck
    with ZipFile(epub) as archive:
        assert archive.read("OEBPS/cover.png") == cover.read_bytes()
    assert manifest["cover_provenance"]["final_cover_sha256"] == sha256_file(cover)


@pytest.mark.parametrize("field,value", [
    ("brief_hash", "stale"), ("skill_sha256", "stale"), ("sha256", "wrong"),
    ("path", "https://example.org/art.png"), ("path", "../art.png"),
    ("contains_reader_text", True), ("documentary_evidence", True),
    ("authorization_reference", ""), ("provider", ""), ("license_use_notes", ""),
])
def test_invalid_artwork_fails_before_canonical_cover(tmp_path: Path, field, value) -> None:
    context, stages, brief, _ = setup_stages(tmp_path)
    handoff = context.run_dir / "cover"
    receipt = supply_artwork(handoff, brief)
    receipt[field] = value
    atomic_write_json(handoff / "artwork-result.json", receipt)
    with pytest.raises(StageFailure, match=".") as error:
        stages["cover"].runner(context)
    assert error.value.code == "COVER_ARTWORK_INVALID"
    assert not (context.edition_dir / "assets/cover.png").exists()


def test_fallback_is_default_and_never_consumes_stray_receipts(tmp_path: Path) -> None:
    context, stages, brief, _ = setup_stages(tmp_path, "none")
    atomic_write_json(context.run_dir / "cover/artwork-result.json", {"invalid": True})
    result = stages["cover"].runner(context)
    final = json.loads((context.edition_dir / "cover-brief.json").read_text(encoding="utf-8"))
    assert final["cover_status"] == "COVER_FALLBACK"
    assert final["hero_art"]["provider_mode"] == "NONE"
    assert not any(path.name == "artwork-result.json" for path in result.inputs)


def test_prepared_provider_missing_result_never_silently_falls_back(tmp_path: Path) -> None:
    context, stages, _, _ = setup_stages(tmp_path)
    with pytest.raises(StageFailure) as error:
        stages["cover"].runner(context)
    assert error.value.code == "COVER_ARTWORK_INVALID"


def test_unknown_provider_never_auto_enables_execution() -> None:
    with pytest.raises(ProviderError, match="supported artwork types"):
        artwork_provider_from_config({"providers": {"artwork": {"type": "local-command", "command": ["paid-tool"]}}})


@pytest.mark.parametrize("code,category", [("COVER_ARTWORK_INVALID", "VALIDATION"),
                                           ("COVER_ARTWORK_CONFIGURATION_INVALID", "ENVIRONMENT")])
def test_artwork_failures_block_without_automatic_retry(code, category) -> None:
    engine = RecoveryEngine(RecoveryPolicy.load(ROOT / "config/recovery-policy.yaml"))
    decision = engine.decide(code, 1)
    assert decision.action == "BLOCK"
    assert decision.category.value == category
    assert decision.max_attempts == 1


def test_symlinked_input_is_rejected(tmp_path: Path) -> None:
    handoff = tmp_path / "handoff"
    handoff.mkdir()
    brief = build_cover_brief(DATE, article(), [], synthetic=True)
    supply_artwork(handoff, brief)
    source = handoff / "artwork.png"
    outside = tmp_path / "outside.png"
    source.rename(outside)
    try:
        source.symlink_to(outside)
    except OSError:
        pytest.skip("host cannot create symlinks")
    with pytest.raises(ProviderError):
        PreparedLocalArtworkProvider().prepare(brief, tmp_path / "output.png", handoff)


@pytest.mark.parametrize("bad_image", [b"not a PNG", None])
def test_invalid_or_undersized_png_is_rejected(tmp_path: Path, bad_image) -> None:
    brief = build_cover_brief(DATE, article(), [], synthetic=True)
    receipt = supply_artwork(tmp_path, brief)
    path = tmp_path / "artwork.png"
    if bad_image is None:
        Image.new("RGB", (10, 10)).save(path)
    else:
        path.write_bytes(bad_image)
    receipt["sha256"] = sha256_file(path)
    atomic_write_json(tmp_path / "artwork-result.json", receipt)
    with pytest.raises(ProviderError):
        PreparedLocalArtworkProvider().prepare(brief, tmp_path / "output.png", tmp_path)
