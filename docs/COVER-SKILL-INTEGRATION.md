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
  -> assets/hero-art.png (deterministic art; provider NONE)
  -> assets/cover.png (one canonical final cover)
  -> cover-brief.json + assets-manifest.json (artwork/final-cover hashes)
  -> edition.html references assets/cover.png
  -> PDF page 1 validated against that PNG (existing RMS tolerance)
  -> EPUB OEBPS/cover.png is the exact PNG; OPF cover-image metadata
  -> final QA + manifest/checkpoint hashes
```

The workflow currently has no configured image-generation provider. The
deterministic fallback and `FALLBACK_REQUIRED`/`NONE` declarations remain honest.
Interactive image tools in a desktop chat do not establish unattended capability
in DRAGON or Codex Cloud. Machine tests cannot certify human art direction.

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
