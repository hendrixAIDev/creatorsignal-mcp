---
name: comment-gap-ideation
description: Mine unanswered viewer questions, retention/comment friction, and latent peer collab requests across YouTube comments and external threads to generate evidence-cited next-video hooks.
---

# `comment-gap-ideation`

Use this workflow when a creator or producer asks: *"What are viewers repeatedly asking for in comments and external threads that we haven't made yet?"*

## Steps
1. **Check Auth (`0` credits)**:
   - Call `get_billing_status()`, or `claim_free_trial()` (60 non-expiring free credits) if no key is stored yet. For higher volume or live X discourse, upgrade via `create_payment_link(plan="starter_pack" | "growth_pack" | "creator_pro")` ($9 / 400 non-expiring default, $29 / 1,500 non-expiring, or $39/mo / 3,000 monthly).
2. **Collect Cross-Silo Audience & Commentary Evidence (`10` credits; `0` for `@MrBeast` showcase)**:
   - Call `scan_creator_signal(handle="<@creator>")`.
   - Confirm YouTube videos (`self_authored: true`) + YouTube viewer comments (`self_authored: false`) alongside external press/HN/podcast coverage via `silo_counts` and `silo_status`.
3. **Generate Brief & Extract Comment Gaps (`40` credits)**:
   - Call `generate_signal_brief(signal_id="<signal_id>")` and inspect `brief.peer_and_comment_gaps` plus `brief.cited_next_video_hooks` (each entry includes inline `evidence_ids` and clickable `evidence_urls`).
4. **Inspect Verbatim Evidence Context (`0` credits)**:
   - Call `get_signal_evidence(signal_id="<signal_id>")` to inspect verbatim `excerpt`, `platform`, `author`, and `engagement` for each cited `evidence_id`.
5. **Output Actionable Ideation Memo**:
   - Rank top 3 `cited_next_video_hooks` by number of supporting `evidence_ids` / distinct platforms corroborated (referencing top-level `independent_silos_count` and `silo_counts`).
   - State exact `audience_friction`, proposed editorial `angle` / `why_now`, and clickable primary proof links from `evidence_urls` for each hook.
