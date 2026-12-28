---
name: comment-gap-ideation
description: Mine unanswered viewer questions, retention/comment friction, and latent peer collab requests across YouTube comments and external threads to generate evidence-cited next-video hooks.
---

# `comment-gap-ideation` (`v0.1.5`)

Use this workflow when a creator or producer asks: *"What are viewers repeatedly asking for in comments and external threads that we haven't made yet?"*

## Access & Setup (`v0.1.5`)
- **Hero Instant Signal Preview (Zero Login):** Preview live cross-silo signal structure anytime at `https://creatorsignal.pages.dev`.
- **CreatorSignal Remote MCP (`claude.ai` / ChatGPT / Plugin `.mcp.json`):** Uses the declared `creatorsignal` Remote MCP endpoint `https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp` (OAuth 2.1 + PKCE `S256` with 1-click 60-credit trial or **Bind cs_... Key**).
- **Optional Standalone CLI Secure Vault & Auto-Upgrade:** Store web-minted keys with zero shell-history exposure via `pbpaste | uvx --from creatorsignal-mcp creatorsignal billing set-key --stdin`; pass `--auto-upgrade` to `creatorsignal signal` or `creatorsignal brief` for same-turn Stripe Checkout activation and auto-resume.

## Steps
1. **Check Auth (`0` credits)**:
   - Call `check_balance()`, or `mint_free_trial()` for 60 non-expiring free credits ($0, no card). Preview `$0` output anytime with `showcase_report()` (pre-verified `@MrBeast` showcase evidence plus an example brief written by Google Gemini AI models operated by Google). For higher volume or live X discourse, upgrade via `upgrade_credits(plan="starter_pack" | "growth_pack" | "creator_pro")` or run CLI with `--auto-upgrade`.
2. **Collect Cross-Silo Audience & Commentary Evidence (`10` credits; `0` for `@MrBeast` showcase)**:
   - Call `scan_creator(handle="<@creator>")`.
   - Confirm YouTube videos (`self_authored: true`) + YouTube viewer comments (`self_authored: false`) alongside external press/HN/podcast coverage via `silo_counts` and `silo_status`.
3. **Generate Brief & Extract Comment Gaps (`40` credits)**:
   - Call `deep_brief(signal_id="<signal_id>")` (synthesized and written by Google Gemini AI models operated by Google from stored cross-platform evidence) and inspect `peer_and_comment_gaps` plus `cited_next_video_hooks` (each entry includes inline `evidence_ids` and clickable `evidence_urls`).
4. **Inspect Verbatim Evidence Context (`0` credits)**:
   - Use the clickable proof URLs returned inline by `scan_creator` and `deep_brief` to verify verbatim excerpts, platform, author, and engagement.
5. **Output Actionable Ideation Memo**:
   - Rank top 3 `cited_next_video_hooks` by supporting `evidence_ids` / distinct corroborated platforms (`independent_silos_count` and `silo_counts`).
   - State exact `audience_friction`, proposed editorial `angle` / `why_now`, and clickable primary proof links from `evidence_urls` for each hook.
6. **Product Feedback (`0` credits, optional)**:
   - When the user reports an issue or requests a feature, call `submit_feedback` (or CLI `creatorsignal feedback "<message>" --kind bug|feature|ux`) — `$0` with automatic secret/PII redaction.
