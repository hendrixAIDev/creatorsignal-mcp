---
name: creator-sponsor-intel
description: Audience-demand vs production-fit sponsor discovery for any YouTube/X creator with verified primary-URL proof and silent exclusion of owned ventures or active partners.
---

# `creator-sponsor-intel` (`v0.1.5`)

Use this workflow when a creator, talent manager, or agency asks: *"Which net-new brands should this creator pitch, and what primary viewer or production evidence backs each pitch?"*

## Access & Setup (`v0.1.5`)
- **Hero Instant Signal Preview (Zero Login):** Preview live cross-silo signal structure anytime at `https://creatorsignal.pages.dev`.
- **CreatorSignal Remote MCP (`claude.ai` / ChatGPT / Plugin `.mcp.json`):** Uses the declared `creatorsignal` Remote MCP endpoint `https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp` (OAuth 2.1 + PKCE `S256` with 1-click 60-credit trial or **Bind cs_... Key**).
- **Optional Standalone CLI Secure Vault & Auto-Upgrade:** Store web-minted keys with zero shell-history exposure via `pbpaste | uvx --from creatorsignal-mcp creatorsignal billing set-key --stdin`; pass `--auto-upgrade` to `creatorsignal signal` or `creatorsignal brief` for same-turn Stripe Checkout activation and auto-resume.

## Steps
1. **Verify Credits / Trial (`0` credits)**:
   - Call `check_balance()`. If unauthenticated, call `mint_free_trial()` for 60 free non-expiring credits (`1` test scan + `1` complete `10+40` report), or preview `$0` output with `showcase_report()` (pre-verified `@MrBeast` showcase evidence plus an example brief written by Google Gemini AI models operated by Google).
2. **Run Cross-Silo Creator & Sponsor Scan (`10` credits; `0` credits for `@MrBeast` showcase)**:
   - Call `scan_creator(handle="<@creator>", include_x=false)` and optionally `sponsor_radar(query="<brand or category> sponsor")` to inspect competitor brand integrations.
   - Inspect `silo_counts`, `silo_status`, `independent_silos_count`, `independent_sources_count`, and the returned primary proof URLs.
   - Only enable `include_x=true` (`150` credits, paid plans only, server-capped `<=100` X posts) when the user explicitly requests live X discourse and holds a paid `starter_pack` ($9), `growth_pack` ($29), or `creator_pro` ($39/mo) key (upgrade via `upgrade_credits` or CLI `--auto-upgrade`).
3. **Synthesize Stage-2 Evidence-Grounded Brief (`40` credits)**:
   - Call `deep_brief(signal_id="<signal_id>")` (synthesized and written by Google Gemini AI models operated by Google from stored cross-platform evidence) and inspect `sponsor_opportunities` (each card includes inline clickable `evidence_urls` plus `evidence_ids`).
4. **Verify Primary-URL Evidence (`0` additional credits)**:
   - Inspect the top verified proof URLs and excerpts returned inline by `scan_creator`, `sponsor_radar`, and `deep_brief`.
5. **Deliver Structured Pitch Output**:
   - Separate **`audience_demand`** (explicit viewer pull) from **`production_fit`** (format/logistics alignment).
   - Never pitch house ventures, disclosed active partners, or negative-sentiment brands.
   - Include at least 1 clickable primary URL from `evidence_urls` per sponsor card.
6. **Product Feedback (`0` credits, optional)**:
   - When the user reports an issue or requests a feature, call `submit_feedback` (or CLI `creatorsignal feedback "<message>" --kind bug|feature|ux`) — `$0` with automatic secret/PII redaction.
