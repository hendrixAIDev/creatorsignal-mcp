# CreatorSignal B2A (v0.1.5) — Agent Quickstart

> Cross-silo creator, sponsorship, and topic intelligence API & Remote MCP Connector (YouTube videos & viewer comments × Google News RSS × Hacker News × Podcasts iTunes/fyyd.de × Wikipedia × optional bounded X Discourse) with deterministic primary-URL purity verification, Zero-Waste auto-refunds, and zero-copy-paste Stripe billing.

## 0. Zero-Login Hero Instant Signal Preview (Web — 5 Seconds)
Visit [https://creatorsignal.pages.dev](https://creatorsignal.pages.dev) and paste any YouTube handle or topic into the **Hero Instant Signal Preview** box — preview verified cross-silo signal structure and the `$0` `@MrBeast` consensus showcase immediately with zero login and no credit card.

## 1. Claude Web / ChatGPT / Claude Desktop (No Code — 20 Seconds)

### Claude Web (`claude.ai`) — 1-Click Remote MCP Connector
1. In **claude.ai**, click **`+` → Connectors → Add custom connector**.
2. Paste the Remote MCP URL:
   ```text
   https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp
   ```
3. Click **Connect** — supports 1-click OAuth 2.1 + PKCE `S256` (mint 60 free trial credits instantly, $0 / no card, or click **Bind cs_... Key** on the consent screen to attach an existing trial/paid/pro key), zero-auth `$0` showcase discovery, or direct keyed URLs (`https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp/k/<YOUR_CS_KEY>`).
4. Optional **Claude Web Skill Pack (`.zip`)**: download [`creatorsignal-claude-skill.zip`](https://creatorsignal.pages.dev/downloads/creatorsignal-claude-skill.zip) and upload via **`claude.ai` → Settings → Capabilities → Skills → Upload skill**.

### Claude Desktop — 1-Click `.mcpb` Desktop Extension (Zero Python / `uv` / `npm`)
1. Download [`creatorsignal.mcpb`](https://creatorsignal.pages.dev/downloads/creatorsignal.mcpb) and double-click to install in Claude Desktop.
2. Leave the API key field blank for instant `$0` showcase + 60-credit free trial minting, or paste your `cs_...` key (stored natively in your OS Keychain).
3. **Zero-Restart `.mcpb` Hot-Reload:** Upgrading via Stripe or saving a paid key into the local `0600` vault (`~/.creatorsignal/credentials.json`) automatically hot-reloads on the next tool call without restarting Claude Desktop.

### ChatGPT Custom GPT Actions — OpenAPI 3.1.0
- **OpenAPI Schema URL:** `https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/openapi.json`
- **Authentication:** Select **API Key → Bearer** and paste a `cs_...` key (use OAuth 2.1 + PKCE `S256` for ChatGPT & Claude MCP Connectors).
- **Privacy Policy:** `https://creatorsignal.pages.dev/privacy`
- **Terms of Service:** `https://creatorsignal.pages.dev/terms`

## 2. Install Local CLI & Stdio MCP Server (MIT — Claude Code / Cursor / Codex)
```bash
uvx creatorsignal-mcp --version  # creatorsignal-mcp 0.1.5
# Or install into your environment:
pip install creatorsignal-mcp
# GitHub fallback (if PyPI mirror is unavailable):
uvx --from git+https://github.com/hendrixAIDev/creatorsignal-mcp creatorsignal-mcp --version
```

```json
{
  "mcpServers": {
    "creatorsignal": {
      "command": "uvx",
      "args": ["creatorsignal-mcp"]
    }
  }
}
```

## 3. Install Bundled Agent Skills (Claude Code / Cursor / Codex)
Install all 4 `SKILL.md` workflows (`creator-sponsor-intel`, `comment-gap-ideation`, `topic-radar`, `brand-sentiment-audit`) into `~/.claude/skills` (or pass `--target ~/.cursor/skills`):
```bash
uvx --from creatorsignal-mcp creatorsignal skills install
```

## 4. Available Remote MCP Tools (9 Tools)
| Remote MCP Tool | Credits | Purpose |
| --- | ---: | --- |
| `showcase_report` | 0 | Deterministic pre-verified `@MrBeast` showcase report & example brief written by Google Gemini AI models operated by Google (8 live HTTP-200 citations; no auth required) |
| `scan_creator` | 0 / 10 / 150 | Multi-silo creator audit (`@MrBeast` showcase = 0; standard = 10; paid `include_x=true` = 150, cap `<=100` X posts) |
| `sponsor_radar` | 10 / 150 | Discover active brand sponsorships, creator integrations, and podcast ad reads with clickable proof URLs |
| `topic_radar` | 10 / 150 | Cross-platform topic/trend conversation radar surfacing viewer questions, polarity, and momentum |
| `deep_brief` | 40 | Cited sponsor-fit, audience buying-intent, and retention brief written by Google Gemini AI models operated by Google (`audience_demand` vs `production_fit` sponsors, gaps, polarity, hooks + 100% inline `evidence_urls`) |
| `mint_free_trial` | 0 | Mint a 60-credit non-expiring trial key ($0, no card) + 1-click `/mcp/k/<key>` Connector URL |
| `check_balance` | 0 | Inspect remaining credit balance, bonus credits, tier, and X-silo eligibility |
| `upgrade_credits` | 0 | Generate 1-click Stripe Checkout URL (`starter_pack` $9/400 default, `growth_pack` $29/1,500, `creator_pro` $39/mo/3,000) or redeem unauthenticated checkout |
| `submit_feedback` | 0 | Submit product feedback, UX notes, feature requests, or sanitized error diagnostics ($0; secrets/emails/phones auto-redacted) |

## 5. CLI Usage (v0.1.5 — Zero-Shell-History Vault & `--auto-upgrade`)
```bash
creatorsignal billing trial
# Already minted or upgraded a key on https://creatorsignal.pages.dev? Store it in the 0600 vault with zero shell-history exposure:
pbpaste | uvx --from creatorsignal-mcp creatorsignal billing set-key --stdin
creatorsignal billing status
creatorsignal signal @MrBeast --json
creatorsignal signal @MKBHD --brief
# Hit HTTP 402? Open Stripe Checkout, poll activation, and auto-resume the exact same command in one turn:
creatorsignal signal "AI coding agents" --include-x --auto-upgrade --json
creatorsignal evidence showcase_mrbeast --json
creatorsignal brief showcase_mrbeast --auto-upgrade
creatorsignal feedback "Podcast RSS fallback missed an episode" --kind bug
creatorsignal skills install
creatorsignal billing checkout               # Defaults to starter_pack ($9 / 400 non-expiring credits)
creatorsignal billing checkout growth_pack   # $29 / 1,500 non-expiring credits
creatorsignal billing checkout creator_pro   # $39/mo / 3,000 monthly credits
creatorsignal billing activate
```

## 6. Paid-Funnel Self-Serve Endpoints & Locked Pricing Lineup
- **Free Trial (`cs_trial_*`)**: **60 non-expiring credits** (`$0`, no card; 1 forgiving test scan + 1 complete `10+40` custom report; `include_x: true` hard-blocked with `HTTP 402`).
- **Starter Pack (Default, `starter_pack`)**: **$9.00** one-time -> **400 non-expiring credits** (`cs_paid_*`).
- **Growth Pack (`growth_pack`)**: **$29.00** one-time -> **1,500 non-expiring credits** (`cs_paid_*`).
- **Pro Subscription (`creator_pro`)**: **$39.00/mo** recurring -> **3,000 credits/month** (`cs_pro_*`). Stacked one-time credit packs are stored as non-expiring bonus credits protected across monthly renewals.
- **Self-Serve Receipts & Subscription Portal:** `POST /v1/billing/portal` (Bearer `cs_paid_*` / `cs_pro_*`) opens the Stripe Customer Portal for invoices, receipts, and subscription management.
- **Trial-to-Paid Key Reconciliation:** `POST /v1/billing/reconcile-key` merges an existing trial key into a paid account while preserving remaining trial credits and existing signal history.
- **Product Feedback Endpoint (`$0`):** `POST /v1/feedback` (and MCP `submit_feedback` / CLI `creatorsignal feedback`) delivers sanitized bug reports, UX notes, and feature requests with automatic secret/PII redaction.
- Failed upstream fetches or empty purity-verified results are **atomically refunded (`0` credits charged)**.
- LLM docs: [`/llms.txt`](https://creatorsignal.pages.dev/llms.txt) · [`/llms-full.txt`](https://creatorsignal.pages.dev/llms-full.txt) · [`/privacy`](https://creatorsignal.pages.dev/privacy) · [`/terms`](https://creatorsignal.pages.dev/terms)
