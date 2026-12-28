---
name: comment-gap-ideation
description: Mine unanswered viewer questions, retention/comment friction, and latent peer collab requests across YouTube comments and external threads to generate evidence-cited next-video hooks.
---

# `comment-gap-ideation`

Use this workflow when a creator or producer asks: *"What are viewers repeatedly asking for in comments and external threads that we haven't made yet?"*

## Steps
1. **Check Auth (`0` credits)**:
   - Call `check_balance()` (local stdio MCP: `get_billing_status()`), or `mint_free_trial()` (local stdio: `claim_free_trial()`) for 60 non-expiring free credits ($0, no card). Preview `$0` output anytime with `showcase_report()`. For higher volume or live X discourse, upgrade via `upgrade_credits(plan="starter_pack" | "growth_pack" | "creator_pro")` (local stdio: `create_payment_link`).
2. **Collect Cross-Silo Audience & Commentary Evidence (`10` credits; `0` for `@MrBeast` showcase)**:
   - Call `scan_creator(handle="<@creator>")` (local stdio: `scan_creator_signal`).
   - Confirm YouTube videos (`self_authored: true`) + YouTube viewer comments (`self_authored: false`) alongside external press/HN/podcast coverage via `silo_counts` and `silo_status`.
3. **Generate Brief & Extract Comment Gaps (`40` credits)**:
   - Call `deep_brief(signal_id="<signal_id>")` (local stdio: `generate_signal_brief`) and inspect `peer_and_comment_gaps` plus `cited_next_video_hooks` (each entry includes inline `evidence_ids` and clickable `evidence_urls`).
4. **Inspect Verbatim Evidence Context (`0` credits)**:
   - Use the clickable proof URLs returned by `scan_creator` (or `get_signal_evidence(signal_id="<signal_id>")` on local stdio MCP) to verify verbatim excerpts, platform, author, and engagement.
5. **Output Actionable Ideation Memo**:
   - Rank top 3 `cited_next_video_hooks` by supporting `evidence_ids` / distinct corroborated platforms (`independent_silos_count` and `silo_counts`).
   - State exact `audience_friction`, proposed editorial `angle` / `why_now`, and clickable primary proof links from `evidence_urls` for each hook.
