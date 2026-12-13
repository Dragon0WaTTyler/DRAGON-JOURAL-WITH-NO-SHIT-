---
name: arabic-editorial-cover-director
description: Direct DRAGON Arabic editorial covers using the complete vendored Alousbou v1.1.0 authority and the existing V5 evidence and publication contracts.
---

Read the complete [Arabic Editorial Cover Director v1.1.0](../../../design/skills/alousbou.cover.v2.md)
from the repository root (`design/skills/alousbou.cover.v2.md`) before directing
a cover. This discovery entry supplements that file; it never replaces or
summarizes its instructions. The relative link is resolved from this directory.

Use `config/cover-system.json`, `dragon.design.build_cover_brief`, and the existing
`cover_direction -> cover -> publication_source -> pdf -> epub -> final_qa`
workflow. See `docs/COVER-SKILL-INTEGRATION.md` for the field and lineage map.
Preserve source/evidence identities and the approved editorial input.

A skill is not an image-generation backend. DRAGON currently uses its explicit
deterministic hero-art fallback with provider mode `NONE` by default. The optional
`prepared-local` artwork adapter consumes a separately authorized, receipt-bound
local PNG through the same cover stage; it never executes a provider. The
`artwork-request.json` handoff includes the complete skill and is PREPARE_ONLY.
Prompts and visual modes do not prove generator availability. Human cover review remains required;
never manufacture review, capabilities, provider evidence, or publication PASS.
