---
name: comment-gap-ideation
description: Mine unanswered viewer questions, retention/comment friction, and latent peer collab requests to generate evidence-cited next-video hooks.
---

# `comment-gap-ideation`

Use this workflow when a creator or producer asks: *"What are viewers repeatedly asking for in comments and external threads that we haven't made yet?"*

## Steps
1. **Check Auth**:
   - Call `get_billing_status()`, or `claim_free_trial()` (60 non-expiring free credits) if no key is stored yet. For higher volume or live X discourse, upgrade via `create_payment_link(plan="starter_pack" | "growth_pack" | "creator_pro")` ($9 / 400 non-expiring default, $29 / 1,500 non-expiring, or $39/mo / 3,000 monthly).
2. **Collect Cross-Silo Audience & Commentary Evidence (`10` credits; `0` for `@MrBeast` showcase)**:
   - Call `scan_creator_signal(handle="<@creator>")`.
3. **Generate Brief & Extract Comment Gaps (`40` credits)**:
   - Call `generate_signal_brief(signal_id="<signal_id>")` and inspect `peer_and_comment_gaps` plus `cited_next_video_hooks`.
4. **Attach Primary Evidence Links (`0` credits)**:
   - Call `get_signal_evidence(signal_id="<signal_id>")` to resolve every cited `evidence_id` to its primary URL, platform, author, and engagement count.
5. **Output Actionable Ideation Memo**:
   - Rank top 3 next-video hooks by cross-silo corroboration (`independent_sources_count`).
   - State exact audience friction, proposed editorial twist, and primary proof link for each hook.
