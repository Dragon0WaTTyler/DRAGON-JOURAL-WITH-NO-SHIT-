# Alousbou Cover Director integration

The complete Arabic Editorial Cover Director v1.1.0 instructions are already
vendored at `design/skills/alousbou.cover.v2.md`. The filename's `v2` is the
DRAGON design-system revision; the skill version is **1.1.0**. Its SHA-256 is
`5b376e4c5bc7484d6881b3a0de8f264d5088b8c4271bc6fc9b2bb51ff1e9cbf3`.
No instructions were removed, rewritten, or replaced by a summary. The new
`.agents/skills/arabic-editorial-cover-director/SKILL.md` makes that authority
discoverable to Codex in a repository checkout. `.gitattributes` preserves its
exact bytes across platforms.

`config/cover-system.json` and `dragon.design.load_cover_skill` validate the
active version, path, frontmatter and hash. `source_path` records the original
Windows import location; the loader reads **repository_path**, never Downloads.
Keep this provenance value intact. The personal installed skill has the same
instruction body but lacks the vendored `version` frontmatter; it is not the
runtime identity and must not overwrite the pinned copy.

| Existing contract | Integration |
| --- | --- |
| Approved final lead, secondary articles, supported claim graph | `pipeline.cover_direction` passes these to `build_cover_brief`; the skill cannot introduce news facts. |
| Skill sections 1–6, 11–17 | Brief selects one archetype A–J and one hero mode, palette, metaphor, typography and supporting architecture. |
| Sections 6–9, 14, 18 | Named actors, factual contradiction, props and quotes retain supported claim IDs; unsupported factual satire is excluded. |
| Sections 7–8 | Art is text-free; Arabic type, metadata and QR are composed separately. An art prompt is not a generated asset. |
| Sections 18–21 | Machine fields and RTL checks supplement the complete visual checklist; human hierarchy, satire and thumbnail review remain required. |

Canonical lineage remains:

```text
approved articles + claim graph + exact skill/config
  -> cover/direction.json (brief_hash)
  -> cover/artwork-request.json (complete skill + brief; PREPARE_ONLY)
  -> assets/hero-art.png (default deterministic art, or opt-in prepared local art)
  -> assets/cover.png (one canonical final cover)
  -> cover-brief.json + assets-manifest.json (artwork/final-cover hashes)
  -> edition.html references assets/cover.png
  -> PDF page 1 validated against that PNG (existing RMS tolerance)
  -> EPUB OEBPS/cover.png is the exact PNG; OPF cover-image metadata
  -> final QA + manifest/checkpoint hashes
```

The workflow currently has no configured image-generation execution backend.
The default deterministic fallback and `FALLBACK_REQUIRED`/`NONE` declarations
remain honest. Interactive image tools in a desktop chat do not establish
unattended capability in DRAGON or Codex Cloud. Machine tests cannot certify
human art direction.

`tests/test_v5_design.py`, `test_v5_assets.py`, `test_v5_publication.py`,
`test_v5_epub.py`, and `test_cloud_cover_lineage.py` verify this integration.
Linux uses a different PDF backend and must pass the same checks in the cloud.

## Cloud typography repair, 2026-12-12

The double-bidi defect is repaired at the existing Pillow text boundary. RAQM
receives logical Unicode with explicit RTL/Arabic layout and LTR isolates for
mixed tokens; BASIC receives reshaped visual order. Measurement uses the same
layout as painting. The complete skill, identity, PDF backend selection and
publication gates remain unchanged.

See [the repair evidence](COVER-TYPOGRAPHY-REPAIR.md) for pixel regressions,
actual visual readback, EPUBCheck results, reproduction commands and remaining
native PDF pagination/inspection limitations. Synthetic visual inspection is
not human cover acceptance or production qualification.

The subsequent [visual rendering stabilization](VISUAL-RENDERING-STABILIZATION.md)
repairs the header-only PDF page and makes contact sheets rasterize actual
painted pages. Canonical cover typography and lineage remain unchanged.

## Offline artwork integration, 2026-12-13

Continues directly from visual stabilization commit
`4818adb075c5c1cad0020728e27d90fd4518c496`. No typography or pagination repair
is repeated. Persistent-state migration is paused; historical packages and
encrypted archives stay local and untouched. Windows remains production owner;
**PRODUCTION_BLOCKED** remains in force.

### Capability and execution boundary

| Existing capability | Authorized use in this integration |
| --- | --- |
| `EditorialProvider`, `LocalCommandEditorialProvider`, `scripts/codex_editorial_provider.py` | Research and article contracts only. They supply no image-generation method; their integration status cannot qualify an artwork backend. |
| `build_hero_art_png` | Existing deterministic, text-free fallback. No provider calls. |
| Interactive image-generation tools | A separate interactive capability. This implementation never invokes them or treats availability as authorization, unattended readiness, or cost approval. |
| `ArtworkProvider` in `dragon/artwork.py` | Local preparation only: deterministic fallback or receipt-bound prepared PNG. No HTTP client, subprocess, upload, service, credential, or automatic paid fallback. |
| `asset_record` / canonical compositor / publication validators | Existing local persistence and provenance, Arabic text composition, HTML/PDF/EPUB identity and finality gates. |

`cover_direction` now checkpoints `cover/artwork-request.json` beside
`direction.json`. The request contains the **complete**, hash-verified skill
instructions, exact structured brief and its hash, plus an art-only prompt.
The prompt carries supported actors, contradiction, evidence prop and claim
references; it excludes unsupported actors and forbids lettering on props.
The complete brief carries typography, teaser and metadata geometry for
separate composition. `execution_policy: PREPARE_ONLY` is a handoff, never a
generation instruction or permission to spend money.

### Optional prepared local result

The repository default is `providers.artwork: {type: none}` in
`config/local-automation.yaml`. To use already authorized artwork, select
`{type: prepared-local}` **before starting a new development run**. This is a
runtime-fingerprinted configuration; do not change it halfway through a run
and bypass `RUNTIME_FINGERPRINT_MISMATCH`.

In this mode the existing `cover` stage waits by failing explicitly with
`COVER_ARTWORK_INVALID` until a valid local result exists. It makes no provider
call and never silently falls back. After artwork is independently prepared
under separate authorization, place these two files beside the request in
the **current run's** `cover/` directory:

- `artwork.png`: decoded, valid PNG, at least 643 × 285 pixels (the existing
  hero field's fallback resolution); text-free, illustrative, never evidence.
- `artwork-result.json`: the receipt below, with real provenance and usage notes.

```json
{
  "schema_version": 1,
  "brief_hash": "<artwork-request.json brief_hash>",
  "skill_sha256": "5b376e4c5bc7484d6881b3a0de8f264d5088b8c4271bc6fc9b2bb51ff1e9cbf3",
  "path": "artwork.png",
  "sha256": "<SHA-256 of artwork.png>",
  "provider": "<actual producing provider>",
  "model": "<actual model>",
  "authorization_reference": "<reference to the separately authorized execution>",
  "license_use_notes": "<actual usage permission and attribution>",
  "contains_reader_text": false,
  "documentary_evidence": false
}
```

The authorization reference records provenance; it does not grant permission
or prove that a service is qualified. The no-text declaration requires actual
visual review; PNG decoding does not detect lettering or judge factual satire.
Human hierarchy, face/prop coherence, RTL, thumbnail and full skill checklist
review remain **REQUIRED**, never synthesized by the importer.

Use the existing targeted `--retry cover` operation for the same unfinished
run (retain `--synthetic` for a synthetic run). It reuses the completed direction
checkpoint and invalidates downstream dependents. Never retry a completed
historical edition to replace its cover; existing finality rules still apply.

The adapter rejects mismatched hashes, missing provenance, remote/escaped
filenames, symlinked inputs, invalid PNGs, and false documentary/text flags.
It persists the exact supplied PNG as `assets/hero-art.png`. The receipt is
retained in `cover-brief.json`; source PNG, receipt and artwork configuration
are declared checkpoint inputs. Both hero and composite are marked
`AI_EDITORIAL_ART`, `ai_generated: true`, `documentary_evidence: false`.
`PREPARED_LOCAL` describes local consumption, not a provider invocation;
`COVER_GENERATED` describes the supplied-art composite. The default path keeps
`COVER_FALLBACK`, provider `NONE`, and its existing deterministic pixels.

The same `assets/cover.png` feeds HTML, PDF page 1 and exact EPUB cover bytes.
No renderer, Arabic shaping code, production gate, scheduler or storage system
is added or changed. `tests/test_cover_artwork.py` validates the handoff with
synthetic shape art, including the supplied-art branch through all formats,
explicit no-process/no-network guards, malformed/stale receipts and honest
fallback behavior. These fixtures do not qualify a real artwork provider.

Validation on Cloud Python 3.12: **143** selected artwork/publication/typography,
provider, orchestrator and acceptance tests passed; **8** recovery tests passed
after adding the required catalog/runbook entries for the two blocking codes.
The publication selection used `DRAGON_CLOUD_EPUBCHECK=1`, exercising real
EPUBCheck 5.3.0 on both default and prepared-art fixtures. Configuration
validation and `git diff --check` passed. The complete pinned skill, Arabic
compositor, CSS stabilization and production switches have no changes from
`4818adb`. No provider execution, billing, archive operation, remote push,
publication, delivery or scheduler activation occurred. Windows execution and
human real-cover acceptance remain unverified.
