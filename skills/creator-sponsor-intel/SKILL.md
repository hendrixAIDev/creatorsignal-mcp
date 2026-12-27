---
name: creator-sponsor-intel
description: Audience-demand vs production-fit sponsor discovery for any YouTube/X creator with verified primary-URL proof and silent exclusion of owned ventures or active partners.
---

# `creator-sponsor-intel`

Use this workflow when a creator, talent manager, or agency asks: *"Which net-new brands should this creator pitch, and what primary viewer or production evidence backs each pitch?"*

## Steps
1. **Verify Credits / Trial (`0` credits)**:
   - Call `get_billing_status()`. If unconfigured, call `claim_free_trial()` (60 free non-expiring credits = 1 test scan + 1 complete `10+40` report). If you already minted a key on `creatorsignal.pages.dev`, save it locally with `creatorsignal billing set-key <YOUR_KEY>`.
2. **Run Cross-Silo Creator Scan (`10` credits; `0` credits for `@MrBeast` showcase)**:
   - Call `scan_creator_signal(handle="<@creator>", include_x=False)`.
   - Inspect `silo_counts`, `silo_status`, `independent_silos_count`, and `independent_sources_count`.
   - Only enable `include_x=True` (`150` credits, paid plans only, server-capped `<=100` X posts) when the user explicitly requests live X discourse and holds a paid `starter_pack` ($9), `growth_pack` ($29), or `creator_pro` ($39/mo) key.
3. **Synthesize Stage-2 Evidence-Grounded Brief (`40` credits)**:
   - Call `generate_signal_brief(signal_id="<signal_id>")` and inspect `brief.sponsor_opportunities` (each card includes inline clickable `evidence_urls` plus `evidence_ids`).
4. **Pull Verbatim Primary-URL Evidence (`0` additional credits)**:
   - Call `get_signal_evidence(signal_id="<signal_id>")` whenever you need full verbatim `excerpt`, `author`, `engagement`, or `purity.self_authored` context for any cited `evidence_id`.
5. **Deliver Structured Pitch Output**:
   - Separate **`audience_demand`** (explicit viewer pull) from **`production_fit`** (format/logistics alignment).
   - Never pitch house ventures, disclosed active partners, or negative-sentiment brands.
   - Include at least 1 clickable primary URL from `evidence_urls` per sponsor card.
