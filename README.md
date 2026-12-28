<!-- mcp-name: io.github.hendrixAIDev/creatorsignal -->

# `creatorsignal-mcp` (`v0.1.5`, MIT)

Cross-silo creator, sponsorship, and topic intelligence **Remote MCP Connector**, **Claude Desktop `.mcpb` Extension**, **CLI**, **Local Stdio MCP Server**, and **Agent Skills** powered by the CreatorSignal B2A API (YouTube videos & viewer comments × Google News RSS × Hacker News × Podcasts iTunes/fyyd.de × Wikipedia × optional bounded X Discourse) — starting with a **zero-login Hero Instant Signal Preview** at [https://creatorsignal.pages.dev](https://creatorsignal.pages.dev), **60 free non-expiring trial credits**, **$9 / $29 non-expiring credit packs**, and **$39/mo Pro subscription**.

## No-Code Setup: Hero Preview, Claude Web, Claude Desktop & ChatGPT

- **Zero-Login Hero Instant Signal Preview:** Paste any YouTube handle or topic at [https://creatorsignal.pages.dev](https://creatorsignal.pages.dev) for instant preview output with no login or card.
- **Claude Web (`claude.ai`) Remote MCP Connector:** `+` → **Connectors** → **Add custom connector** → `https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp` (supports 1-click OAuth 2.1 + PKCE `S256` with 60 free credits or **Bind cs_... Key**, Zero-Auth showcase, and `/mcp/k/<key>`)
- **Claude Desktop 1-Click Extension (`.mcpb` — zero Python/uv/npm + zero-restart vault hot-reload):** [`creatorsignal.mcpb`](https://creatorsignal.pages.dev/downloads/creatorsignal.mcpb)
- **Claude Web Skill Pack (`.zip`):** [`creatorsignal-claude-skill.zip`](https://creatorsignal.pages.dev/downloads/creatorsignal-claude-skill.zip) (`Settings → Capabilities → Skills → Upload skill`)
- **ChatGPT Custom GPT Action (OpenAPI 3.1.0):** `https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/openapi.json` ([Privacy](https://creatorsignal.pages.dev/privacy) · [Terms](https://creatorsignal.pages.dev/terms))

## Quickstart (Standalone CLI — `v0.1.5`)

```bash
# Run via uvx without global install
uvx creatorsignal-mcp --version  # creatorsignal-mcp 0.1.5

# GitHub fallback (if PyPI mirror is unavailable)
uvx --from git+https://github.com/hendrixAIDev/creatorsignal-mcp creatorsignal-mcp --version

# 1. Mint a 60-credit non-expiring free trial key (zero credit card)
uvx --from creatorsignal-mcp creatorsignal billing trial

# Already minted or upgraded a key on https://creatorsignal.pages.dev?
# Pipe from clipboard into the 0600 local vault (zero shell-history exposure):
pbpaste | uvx --from creatorsignal-mcp creatorsignal billing set-key --stdin

# 2. Replay the verified @MrBeast showcase report & brief written by Google Gemini AI models operated by Google (0 credits)
creatorsignal signal @MrBeast --json
creatorsignal evidence showcase_mrbeast --json
creatorsignal brief showcase_mrbeast

# 3. Scan any creator or topic across free silos (10 credits) + Stage-2 brief written by Google Gemini AI models operated by Google (+40 credits)
creatorsignal signal "AI coding agents" --brief

# 4. Same-turn auto-upgrade on HTTP 402 (opens Stripe Checkout, polls activation, auto-resumes):
creatorsignal signal "AI coding agents" --include-x --auto-upgrade --json
creatorsignal brief sig_... --auto-upgrade

# 5. Upgrade manually or manage billing
creatorsignal billing checkout               # $9 (default) — 400 non-expiring credits (starter_pack)
creatorsignal billing checkout growth_pack   # $29 — 1,500 non-expiring credits
creatorsignal billing checkout creator_pro   # $39/mo — 3,000 monthly credits
creatorsignal billing activate

# 6. Submit $0 product feedback or sanitized error diagnostics (secrets/PII auto-redacted)
creatorsignal feedback "Add podcast chapter timestamps" --kind feature
```

## Paid-Funnel & Self-Serve Billing Endpoints
- **Self-Serve Billing & Receipts Portal:** `POST /v1/billing/portal` (Bearer paid/pro key) opens the Stripe Customer Portal for invoices, receipts, and subscription management.
- **Trial-to-Paid Key Reconciliation:** `POST /v1/billing/reconcile-key` merges an existing trial key into a paid account without losing remaining trial credits or signal history.
- **Product Feedback (`$0`, 0 credits):** `POST /v1/feedback`, MCP tool `submit_feedback`, or CLI `creatorsignal feedback`.

## MCP Configuration (Declared Remote MCP Server)

The plugin manifest (`.claude-plugin/plugin.json` -> `.mcp.json`) connects directly to the CreatorSignal Remote MCP server:

```json
{
  "mcpServers": {
    "creatorsignal": {
      "type": "http",
      "url": "https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp"
    }
  }
}
```

Strategic briefs (`deep_brief`) and showcase briefs (`showcase_report`) are written by **Google Gemini AI models operated by Google** using real YouTube, podcast, news, Hacker News, Wikipedia, and optional X evidence.

## Install Included Agent Skills (`skills/`)

Install all 4 bundled `SKILL.md` playbooks into `~/.claude/skills` (or `--target ~/.cursor/skills`) with one command:

```bash
uvx --from creatorsignal-mcp creatorsignal skills install
# Custom target directory:
uvx --from creatorsignal-mcp creatorsignal skills install --target ~/.cursor/skills
```

- `skills/creator-sponsor-intel/SKILL.md` — Audience-demand vs production-fit sponsor discovery with primary quote links
- `skills/comment-gap-ideation/SKILL.md` — Unanswered viewer questions & retention/comment friction mining
- `skills/topic-radar/SKILL.md` — Cross-silo topic/trend corroboration across YouTube × News × HN × Podcasts × Wiki × X
- `skills/brand-sentiment-audit/SKILL.md` — Creator/brand trust drivers vs risk polarities

## Privacy Policy & Terms

- **Privacy Policy:** https://creatorsignal.pages.dev/privacy.html (zero collection of unrelated conversation history; public signal indexing only; hashed credentials; 90-day max retention with deletion within 7 business days via `hendrix.ai.dev@gmail.com`).
- **Terms of Service:** https://creatorsignal.pages.dev/terms.html
