---
name: brand-sentiment-audit
description: Audit creator or brand trust drivers versus negative risk polarities using cross-silo external evidence before signing sponsorships or campaigns.
---

# `brand-sentiment-audit`

Use this workflow when a brand, agency, or creator asks: *"What are the real trust drivers vs reputation risk polarities for this creator or brand over recent external coverage?"*

## Steps
1. **Verify Billing & Upgrade Path**:
   - Call `get_billing_status()`. Mint a 60-credit free trial with `claim_free_trial()` if unconfigured; if the user needs live X discourse (`include_x=True`), ask them to confirm `starter_pack` ($9 / 400 non-expiring credits, default), `growth_pack` ($29 / 1,500 non-expiring credits), or `creator_pro` ($39/mo / 3,000 credits/mo) and call `create_payment_link(plan=...)`.
2. **Run Cross-Silo Scan (`10` credits standard / `150` credits paid X-enriched)**:
   - Call `scan_creator_signal(handle="<@creator>")` or `scan_topic_signal(topic="<brand>")`.
   - Confirm `reputation_polarity` counts (`positive`, `neutral`, `negative`) and `purity_audit` (self-authored posts automatically excluded).
3. **Generate Risk & Trust Synthesis (`40` credits)**:
   - Call `generate_signal_brief(signal_id="<signal_id>")` and inspect `reputation_polarity_summary.trust_drivers` vs `risk_polarities`.
4. **Verify Primary Citations (`0` credits)**:
   - Call `get_signal_evidence(signal_id="<signal_id>")` so every risk and trust claim carries an exact verbatim excerpt and clickable primary URL.
5. **Deliver Go / Caution / Guardrails Brief**:
   - Present balanced positive trust drivers, concrete negative risk triggers, and brand-safety guardrails with zero unverified claims.
