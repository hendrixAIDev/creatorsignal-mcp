---
name: creator-sponsor-intel
description: Audience-demand vs production-fit sponsor discovery for any YouTube/X creator with verified primary-URL proof and silent exclusion of owned ventures or active partners.
---

# `creator-sponsor-intel`

Use this workflow when a creator, talent manager, or agency asks: *"Which net-new brands should this creator pitch, and what primary viewer or production evidence backs each pitch?"*

## Steps
1. **Verify Credits / Trial (`0` credits)**:
   - Call `check_balance()` (local stdio MCP: `get_billing_status()`). If unauthenticated, call `mint_free_trial()` (local stdio: `claim_free_trial()`) for 60 free non-expiring credits (`1` test scan + `1` complete `10+40` report), or preview `$0` output with `showcase_report()`.
2. **Run Cross-Silo Creator & Sponsor Scan (`10` credits; `0` credits for `@MrBeast` showcase)**:
   - Call `scan_creator(handle="<@creator>", include_x=false)` (local stdio: `scan_creator_signal`) and optionally `sponsor_radar(query="<brand or category> sponsor")` to inspect competitor brand integrations.
   - Inspect `silo_counts`, `silo_status`, `independent_silos_count`, `independent_sources_count`, and the returned primary proof URLs.
   - Only enable `include_x=true` (`150` credits, paid plans only, server-capped `<=100` X posts) when the user explicitly requests live X discourse and holds a paid `starter_pack` ($9), `growth_pack` ($29), or `creator_pro` ($39/mo) key (upgrade via `upgrade_credits` / local stdio `create_payment_link`).
3. **Synthesize Stage-2 Evidence-Grounded Brief (`40` credits)**:
   - Call `deep_brief(signal_id="<signal_id>")` (local stdio: `generate_signal_brief`) and inspect `sponsor_opportunities` (each card includes inline clickable `evidence_urls` plus `evidence_ids`).
4. **Pull Additional Verbatim Primary-URL Evidence (`0` additional credits)**:
   - Remote `scan_creator` / `sponsor_radar` include top verified proof URLs inline; on local stdio MCP, call `get_signal_evidence(signal_id="<signal_id>")` when full verbatim excerpts are needed.
5. **Deliver Structured Pitch Output**:
   - Separate **`audience_demand`** (explicit viewer pull) from **`production_fit`** (format/logistics alignment).
   - Never pitch house ventures, disclosed active partners, or negative-sentiment brands.
   - Include at least 1 clickable primary URL from `evidence_urls` per sponsor card.
