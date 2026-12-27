---
name: topic-radar
description: Cross-silo topic and trend corroboration across YouTube, Google News RSS, Hacker News, Apple Podcasts, Wikipedia, and optional bounded X Discourse.
---

# `topic-radar`

Use this workflow when a strategist, researcher, or creator asks: *"Is this topic actually breaking out across multiple independent platforms, or is it isolated noise?"*

## Steps
1. **Ensure Active Key (`0` credits)**:
   - Call `get_billing_status()` (or `claim_free_trial()` for 60 free non-expiring credits). Paid plans unlocking `include_x=True`: `starter_pack` ($9 / 400 non-expiring default), `growth_pack` ($29 / 1,500 non-expiring), and `creator_pro` ($39/mo / 3,000 monthly).
2. **Run Multi-Silo Topic Scan (`10` credits standard / `150` credits paid with `include_x=True`)**:
   - Call `scan_topic_signal(topic="<topic>", include_x=False)`.
   - Inspect `silo_counts`, `silo_status`, `independent_silos_count` (distinct external platforms), `independent_sources_count` (distinct external source authors), and `purity_audit.purity_pass_rate`.
   - Note: if no purity-verified evidence exists, CreatorSignal atomically refunds credits (`0` credits charged) and returns per-silo diagnostics in `silo_status`.
3. **Inspect Primary URLs & Publishers (`0` credits)**:
   - Call `get_signal_evidence(signal_id="<signal_id>")` to verify body-citation matches across distinct platforms, including clean excerpts, `publisher` / `publisher_url` metadata on news items, and Wikipedia attention baselines.
4. **Optional Deep Brief (`40` credits)**:
   - If the user wants narrative hooks and polarity synthesis with inline `evidence_urls`, call `generate_signal_brief(signal_id="<signal_id>")`.
5. **Report Corroboration Verdict**:
   - State `independent_silos_count` (how many distinct platforms confirm the trend) alongside `independent_sources_count`, list top clickable URLs per platform, and flag single-platform echo chambers clearly.
