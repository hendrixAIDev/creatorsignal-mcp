---
name: topic-radar
description: Cross-silo topic and trend corroboration across YouTube, Google News RSS, Hacker News, Apple Podcasts, Wikipedia, and optional bounded X Discourse.
---

# `topic-radar`

Use this workflow when a strategist, researcher, or creator asks: *"Is this topic actually breaking out across multiple independent platforms, or is it isolated noise?"*

## Steps
1. **Ensure Active Key**:
   - Call `get_billing_status()` (or `claim_free_trial()` for 60 free non-expiring credits). Paid plans unlocking `include_x=True`: `starter_pack` ($9 / 400 non-expiring default), `growth_pack` ($29 / 1,500 non-expiring), and `creator_pro` ($39/mo / 3,000 monthly).
2. **Run Multi-Silo Topic Scan (`10` credits standard / `150` credits paid with `include_x=True`)**:
   - Call `scan_topic_signal(topic="<topic>", include_x=False)`.
   - Inspect `silo_counts`, `independent_sources_count`, and `purity_audit.purity_pass_rate`.
   - Note: if no purity-verified evidence exists, CreatorSignal atomically refunds credits (`0` credits charged).
3. **Inspect Primary URLs (`0` credits)**:
   - Call `get_signal_evidence(signal_id="<signal_id>")` to verify body-citation matches across distinct platforms.
4. **Optional Deep Brief (`40` credits)**:
   - If the user wants narrative hooks and polarity synthesis, call `generate_signal_brief(signal_id="<signal_id>")`.
5. **Report Corroboration Verdict**:
   - State how many independent silos confirm the trend, list top primary URLs per platform, and flag single-platform echo chambers clearly.
