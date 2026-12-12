# DRAGON canonical roadmap and production-to-evolution status

Updated 2026-12-12 for workflow consolidation and **OpenAI Codex Cloud**
readiness. This is the canonical repository roadmap. `SPEC-v5.md`,
`docs/LOCAL-AUTOMATION.md`, and `docs/LOCAL-CUTOVER.md` retain their authority.
Cloud development qualification does not transfer production ownership from
Windows or authorize a second runtime. Production remains **BLOCKED**.

## Consolidated execution milestones

| Milestone | Status | Exit evidence / dependency |
| --- | --- | --- |
| Alousbou Cover Skill v1.1.0 integration | IMPLEMENTED; CLOUD_CHECK_PENDING | Complete pinned skill, Codex discovery entry, existing evidence-aware brief and canonical HTML/PDF/EPUB lineage. See `COVER-SKILL-INTEGRATION.md`; human visual acceptance remains open. |
| Unified Arabic HTML, PDF and EPUB design | PARTIAL | Existing shared Arabic content, RTL metadata, design tokens and canonical cover. EPUB still uses its own reflow CSS; Linux WeasyPrint differs from Windows Pillow. Require cross-format Arabic/visual acceptance before calling this unified design complete. |
| Codex Cloud migration | PREPARED; NOT_VALIDATED | `CODEX-CLOUD-MIGRATION.md` and `CODEX-CLOUD-PORTABILITY.md`; candidate setup and bounded provider-free smoke. GitHub synchronization and a real cloud run are still required. |
| Autonomous runtime qualification | BLOCKED | Prove the unchanged Codex provider interface in the target environment, source access, persisted state/memory, interruption/recovery, locking and reviewed current-runtime evidence. No inherited local credentials or subscriptions assumed. |
| First accepted production edition | BLOCKED | Fresh separately authorized real trial, sufficient primary/independent evidence, human review, editorial/fact-check/Arabic/cover/PDF/EPUB/final QA, immutable hashes and required archive proof. |
| Autonomous daily production | NOT_STARTED | First accepted edition plus existing cutover acceptance, three consecutive unattended runs, reviewed scheduler evidence and one explicitly authorized production owner. No scheduling changes in readiness work. |

No Claude Code compatibility layer, alternate-provider migration, cross-agent
handoff, or additional paid service is a prerequisite. The existing provider
interfaces, evidence requirements, section inventory, finality and production
gates remain unchanged.

## Preserved phase register

The following records the earlier phase baseline; later safe checks do not
retroactively qualify its trials or editions.

| Phase | Status | Current acceptance evidence |
| --- | --- | --- |
| 1. Production Baseline Freeze | COMPLETE | Clean source tree; explicit generated-artifact policy; V4/V5 workflow scope; 380 passed, 2 skipped. |
| 2. Real V5 Production Proof | BLOCKED | The one 2026-09-11 provider trial failed at the primary/independent evidence gate. The offline linking-and-demotion repair passes; a new trial still requires fresh authorization and must succeed. |
| 3. Scheduler and Cutover | NOT_STARTED | Must follow a valid real V5 edition and archive proof. |
| 4. Source Intelligence Hardening | NOT_STARTED | Existing Trafilatura/normalization path remains preserved. |
| 5. Journalism Verification Hardening | NOT_STARTED | Existing claim graph and deterministic validators remain preserved. |
| 6. Scientific Evidence Engine | NOT_STARTED | Existing science-integrity gate remains preserved. |
| 7. Investigation Engine | NOT_STARTED | Existing persistent dossier model remains preserved. |
| 8. Cover/Data-Visual Upgrade | NOT_STARTED | Current fallback, layout, PDF and EPUB paths remain preserved. |
| 9. Delivery | NOT_STARTED | WhatsApp stays optional and disabled. |
| 10. Evolution Lab | NOT_STARTED | Current benchmark/promotion safeguards remain non-mutating. |
| 11. Advanced Optional Intelligence | NOT_STARTED | No optional framework is a current production dependency. |

This status register mirrors the active top-level Goal. A phase may advance
only with its specified tests and real evidence; code presence alone is not a
completion signal.
