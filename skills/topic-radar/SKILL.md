---
name: topic-radar
description: Cross-silo topic and trend corroboration across YouTube, Google News RSS, Hacker News, Apple Podcasts, Wikipedia, and optional bounded X Discourse.
---

# `topic-radar` (`v0.1.5`)

Use this workflow when a strategist, researcher, or creator asks: *"Is this topic actually breaking out across multiple independent platforms, or is it isolated noise?"*

## Access & Setup (`v0.1.5`)
- **Hero Instant Signal Preview (Zero Login):** Preview live cross-silo signal structure anytime at `https://creatorsignal.pages.dev`.
- **Remote Web MCP (`claude.ai` / ChatGPT):** Connect `https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp` (OAuth 2.1 + PKCE `S256` with 1-click 60-credit trial or **Bind cs_... Key**).
- **Local CLI Secure Vault & Auto-Upgrade:** Store web-minted keys with zero shell-history exposure via `pbpaste | uvx --from creatorsignal-mcp creatorsignal billing set-key --stdin`; pass `--auto-upgrade` to `creatorsignal signal` or `creatorsignal brief` for same-turn Stripe Checkout activation and auto-resume.

## Steps
1. **Ensure Active Key (`0` credits)**:
   - Call `check_balance()` (local stdio MCP: `get_billing_status()`) or `mint_free_trial()` (local stdio: `claim_free_trial()`) for 60 free non-expiring credits. Paid plans unlocking `include_x=true` via `upgrade_credits` (local stdio: `create_payment_link`) or CLI `--auto-upgrade`: `starter_pack` ($9 / 400 non-expiring default), `growth_pack` ($29 / 1,500 non-expiring), and `creator_pro` ($39/mo / 3,000 monthly).
2. **Run Multi-Silo Topic Scan (`10` credits standard / `150` credits paid with `include_x=true`)**:
   - Call `topic_radar(topic="<topic>", include_x=false)` (local stdio: `scan_topic_signal`). For brand sponsorship angles, use `sponsor_radar(query="<brand> sponsor")`.
   - Inspect `silo_counts`, `silo_status`, `independent_silos_count` (distinct external platforms), `independent_sources_count` (distinct external source authors), and `purity_audit.purity_pass_rate`.
   - If no purity-verified evidence exists, CreatorSignal atomically refunds credits (`0` credits charged) and returns per-silo diagnostics in `silo_status`.
3. **Inspect Primary URLs & Publishers (`0` credits)**:
   - Review the primary proof URLs returned inline by `topic_radar` (or call `get_signal_evidence(signal_id="<signal_id>")` on local stdio MCP) to verify clean excerpts, publisher metadata, and Wikipedia attention baselines.
4. **Optional Deep Brief (`40` credits)**:
   - If narrative hooks and polarity synthesis with inline `evidence_urls` are requested, call `deep_brief(signal_id="<signal_id>")` (local stdio: `generate_signal_brief`).
5. **Report Corroboration Verdict**:
   - State `independent_silos_count` (how many distinct platforms confirm the trend) alongside `independent_sources_count`, list top clickable URLs per platform, and flag single-platform echo chambers clearly.
6. **Product Feedback (`0` credits, optional)**:
   - When the user reports an issue or requests a feature, call `submit_feedback` (or CLI `creatorsignal feedback "<message>" --kind bug|feature|ux`) — `$0` with automatic secret/PII redaction.
