---
name: brand-sentiment-audit
description: Audit creator or brand trust drivers versus negative risk polarities using cross-silo external evidence before signing sponsorships or campaigns.
---

# `brand-sentiment-audit` (`v0.1.5`)

Use this workflow when a brand, agency, or creator asks: *"What are the real trust drivers vs reputation risk polarities for this creator or brand over recent external coverage?"*

## Access & Setup (`v0.1.5`)
- **Hero Instant Signal Preview (Zero Login):** Preview live cross-silo signal structure anytime at `https://creatorsignal.pages.dev`.
- **Remote Web MCP (`claude.ai` / ChatGPT):** Connect `https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp` (OAuth 2.1 + PKCE `S256` with 1-click 60-credit trial or **Bind cs_... Key**).
- **Local CLI Secure Vault & Auto-Upgrade:** Store web-minted keys with zero shell-history exposure via `pbpaste | uvx --from creatorsignal-mcp creatorsignal billing set-key --stdin`; pass `--auto-upgrade` to `creatorsignal signal` or `creatorsignal brief` for same-turn Stripe Checkout activation and auto-resume.

## Steps
1. **Verify Billing & Upgrade Path (`0` credits)**:
   - Call `check_balance()` (local stdio MCP: `get_billing_status()`). Mint a 60-credit free trial with `mint_free_trial()` (local stdio: `claim_free_trial()`) if unauthenticated; for live X discourse (`include_x=true`), upgrade via `upgrade_credits(plan=...)` (local stdio: `create_payment_link`) to `starter_pack` ($9 / 400 non-expiring credits), `growth_pack` ($29 / 1,500 non-expiring credits), or `creator_pro` ($39/mo / 3,000 credits/mo) — or run CLI with `--auto-upgrade`.
2. **Run Cross-Silo Scan (`10` credits standard / `150` credits paid X-enriched)**:
   - Call `scan_creator(handle="<@creator>")` (local stdio: `scan_creator_signal`), `sponsor_radar(query="<brand> sponsor")`, or `topic_radar(topic="<brand>")` (local stdio: `scan_topic_signal`).
   - Inspect `reputation_polarity` (`positive`, `neutral`, `negative`), `silo_status`, `independent_silos_count`, and `purity_audit`.
3. **Generate Risk & Trust Synthesis (`40` credits)**:
   - Call `deep_brief(signal_id="<signal_id>")` (local stdio: `generate_signal_brief`) and inspect `reputation_polarity_summary.trust_drivers` vs `risk_polarities` (each theme carries inline clickable `evidence_urls` and `evidence_ids`).
4. **Verify Primary Citations (`0` credits)**:
   - Cross-check inline clickable proof URLs from the scan and brief (or call `get_signal_evidence(signal_id="<signal_id>")` on local stdio MCP for full verbatim excerpts).
5. **Deliver Go / Caution / Guardrails Brief**:
   - Present balanced positive trust drivers, concrete negative risk triggers, and brand-safety guardrails with clickable primary URLs and zero unverified claims.
6. **Product Feedback (`0` credits, optional)**:
   - When the user reports an issue or requests a feature, call `submit_feedback` (or CLI `creatorsignal feedback "<message>" --kind bug|feature|ux`) — `$0` with automatic secret/PII redaction.
