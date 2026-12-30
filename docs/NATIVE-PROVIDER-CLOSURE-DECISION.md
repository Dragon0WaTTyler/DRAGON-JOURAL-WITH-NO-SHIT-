# Native provider closure decision — 2026-12-30

**NATIVE_PROVIDER_ACCEPTANCE_PARTIAL. PRODUCTION_STATUS: BLOCKED.**
This is an implementation and capability decision, not a live acceptance receipt.
The original private milestone is preserved; its reviewed transfer starts at
merged main `4fb27be6a8e7c087f0d908abf27adf27043718cd` (PR #10).

## Frozen qualification candidate

The isolated official Codex 0.180.0 Windows x64 package is the candidate. Its main
executable SHA-256 is
`1ced3037c27ab68bd7e53e7ef5801293fea743ec7474b6318d2788c8d0bbf9a2`.
The approved complete bundle has 48 files. Authenticated, non-generative model
metadata established `gpt-6.1-terra` availability and medium reasoning support.
The explicit candidate is Terra / medium / Standard. The adapter's supported
per-process settings are `DRAGON_CODEX_BINARY`, `DRAGON_CODEX_MODEL`,
`DRAGON_CODEX_REASONING_EFFORT=medium`, `DRAGON_CODEX_SERVICE_TIER=standard`
(native `default`), and `DRAGON_CODEX_RESEARCH_MODE=HOST_CONTROLLED`.
No global or production settings change. No routing, fallback or second model
call is added. Standard request configuration is not a billing guarantee.

Prior contained help/config/model-catalog checks are reused as historical
compatibility evidence. Direct `--effort`, `--service-tier` and `--web-search`
interfaces are supported; the existing adapter's equivalent configuration
arguments also parsed successfully. There is no demonstrated need to upgrade
again. Serving behavior, Arabic editorial quality and unattended model work
remain untested. No generation occurred.

## Registry and dispatch coverage

The source inspected is the exact release source commit
[`cc8ab2e`](https://github.com/openai/codex/tree/cc8ab2ea5654c15673ca3095fee461c88429a0c3).
Source inspection is not a reproducible-build attestation for the installed
binary, and read-only app-server configuration is not the effective registry
of the adapter's `exec --ignore-user-config` generation path.

| Tool route | Registration controls | Dispatch controls | Enforcement evidence | Remaining gap |
| --- | --- | --- | --- | --- |
| Hosted search | `web_search=disabled` omits the hosted spec; standalone `web::run` also checks this mode | Missing registered handlers are rejected locally; hosted work has a separate boundary | Pinned hosted/spec-plan source; native parser and configuration read-back | No genuine hosted deny test or complete generation-path inventory |
| Shell/commands | `shell_tool=false` gates shell registration | Registered-tool lookup; local sandbox and approval policy apply to eligible commands | Pinned shell-plan and registry source; feature read-back | Read-only filesystem is not universal network denial; code/extension routes need separate coverage |
| MCP | Per-server enablement and tool filtering, with separate exposure settings | Prepared call/catalog lease, admission and approval policies | Pinned MCP call implementation; known configured servers disabled in earlier probe | All registration sources/environments not enumerated. Surface omission is not a universal dispatch deny |
| Browser/computer | Separate browser/computer feature switches | Route-specific handlers and host services | Known switches read back disabled | No proof covering every host-owned browser/extension path |
| Connectors/apps | Apps feature plus connector-specific configuration | Host-owned app metadata and MCP admission | Pinned MCP source and prior config observations | Host-owned routes differ from user MCP; no complete deny-policy read-back |
| Plugins | Plugins and remote-plugin feature controls | Controls of each tool supplied by a plugin | Feature metadata/config read-back | Plugin disablement alone does not prove all supplied capabilities absent |
| Specialized tools | Tool-specific feature gates, including image generation | Runtime-specific executors and hooks | Pinned plan/registry source | No universal deny switch demonstrated across specialized/hosted tools |
| Dynamic and extension capabilities | Dynamic specs and external executors registered through separate functions | Registered handlers can dispatch; unknown names are rejected | Pinned dynamic/extension registration and registry dispatch source | No supported complete pre-generation registry plus immutable deny-all policy exposed to this adapter |

Registration evidence comes from
[tool planning](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/spec_plan.rs),
[hosted search](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/hosted_spec.rs),
[local dispatch](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/tools/registry.rs)
and [MCP calls](https://github.com/openai/codex/blob/cc8ab2ea5654c15673ca3095fee461c88429a0c3/codex-rs/core/src/mcp_tool_call.rs).
The inspected stable app-server request schema did not establish the missing
complete policy/registry interface. This is a specific unestablished capability,
not a claim that an observed bypass succeeded.

Some local `PreToolUse` denials block dispatch. They do not cover every hosted,
direct-app or specialized route; errors may fail open. Model-request hooks are
observational. They cannot serve as a universal policy or hard request budget.
See [official hook coverage](https://learn.chatgpt.com/docs/hooks).
No hook, prompt, feature echo or partial event stream is treated as closure.

## Decision and alternatives

Keep `HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED` unconditional. Do not try
further speculative configurations or patch upstream internals. A native launch
also fails closed inside the new accounted-acquisition scope, even if DEFAULT
mode was requested: native source-capable tools are outside that ledger.

The smallest next step is owner review of this capability boundary and a draft
upstream question requesting a supported, exhaustive pre-dispatch registry,
deny policy and coverage guarantees for hosted/dynamic routes. No question has
been sent on the owner's behalf. A supported upstream closed interface would
preserve the preferred model/authentication and single invocation, but requires
fresh qualification and could change executable identity.

Continuing provider-free host acquisition qualification is independently
supported. It cannot qualify the native analysis step. A different documented
tool-free inference interface would require a separate architecture, entitlement,
quality, security and cost review plus explicit owner authorization. No compatible
replacement using the current ChatGPT-authenticated adapter is established here;
no provider substitution or paid API integration is implemented or recommended
as an automatic workaround.

## Accounting and qualification limits

[Shared host acquisition accounting](UNIFIED-ACQUISITION-ACCOUNTING.md) now has
offline reservations at known transport entry points. Browser traffic and source
HEAD probes fail closed in that scope. The complete daily acquisition path is
therefore still unqualified; the scope is opt-in library infrastructure and is
not enabled in production or exposed as a new live acceptance option.

One local research invocation is distinct from remote model requests. CLI token
counters describe observed completions; they do not establish all remote requests,
reasoning tokens, cancellation, included allowance or total cash cost. SearXNG
query counts do not bound its upstream engine fan-out. Body-byte reservations
do not measure TLS/header/wire bytes or browser traffic. No financial ceiling is
claimed, and no purchased credits or account changes are authorized.

`native_runtime_identity` binds every installed package file, metadata and helper
path into isolated configuration identity. An altered helper now invalidates the
manifest even when the main executable is unchanged. This is identity binding,
not proof that helpers or hosted tools executed safely. The previous standalone
runtime remains supported with helper coverage explicitly unestablished.

Current scheduler state must be observed independently; documentation never
activates it. Fresh runtime snapshots, regressions, source review and private
bundles can proceed. An eligible closed-profile receipt and live provider window
must wait. Browser offline controls and archive durability can be regenerated at
the final clean commit, but a public browser probe requires separate approval
after the supported restriction profile is settled. No old receipt qualifies
this changed implementation. Production, V4 fallback and historical editions
remain unchanged.
