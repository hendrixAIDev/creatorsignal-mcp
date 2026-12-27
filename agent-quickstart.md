# CreatorSignal B2A — Agent Quickstart

> Cross-silo creator & topic intelligence API (YouTube videos & viewer comments × Google News RSS × Hacker News × Apple Podcasts × Wikipedia × optional bounded X Discourse) with deterministic primary-URL purity verification and zero-copy-paste Stripe billing.

## 1. Install (Zero Setup)
```bash
uvx creatorsignal-mcp --version
# Or install into your environment:
pip install creatorsignal-mcp
# GitHub fallback (if PyPI mirror is unavailable):
uvx --from git+https://github.com/hendrixAIDev/creatorsignal-mcp creatorsignal-mcp --version
```

## 2. Configure MCP Server (Claude Code / Cursor / Codex)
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

## 3. Install Bundled Agent Skills
Install all 4 `SKILL.md` workflows (`creator-sponsor-intel`, `comment-gap-ideation`, `topic-radar`, `brand-sentiment-audit`) into `~/.claude/skills` (or pass `--target ~/.cursor/skills`):
```bash
uvx --from creatorsignal-mcp creatorsignal skills install
```

## 4. Available MCP Tools
| Tool | Credits | Purpose |
| --- | ---: | --- |
| `claim_free_trial` | 0 | Mint a 60-credit non-expiring salted-IP `cs_trial_*` key into `~/.creatorsignal/credentials.json` |
| `scan_creator_signal` | 0 / 10 / 150 | Multi-silo creator scan (`@MrBeast` showcase = 0; standard = 10; paid `include_x=true` = 150, cap `<=100` X posts) |
| `scan_topic_signal` | 0 / 10 / 150 | Cross-silo topic/trend corroboration across YouTube × News × HN × Podcasts × Wiki × optional X |
| `get_signal_evidence` | 0 | Retrieve verified primary-URL excerpts, source IDs, purity flags, and corroboration counts |
| `generate_signal_brief` | 40 | Stage-2 `gemini-4-neon` structured brief (`audience_demand` vs `production_fit` sponsors, gaps, polarity, hooks + inline `evidence_urls`) |
| `create_payment_link` | 0 | Auto-open Stripe Checkout (`starter_pack` $9 default / `growth_pack` $29 / `creator_pro` $39/mo) & auto-activate |
| `activate_paid_key` | 0 | Redeem pending Stripe Checkout session into local vault (masked key previews only) |
| `get_billing_status` | 0 | Inspect active tier, masked key preview, pending checkouts, and live credit balance |

## 5. CLI Usage
```bash
creatorsignal billing trial
# Already minted a key on https://creatorsignal.pages.dev? Save it locally:
creatorsignal billing set-key cs_trial_...
creatorsignal billing status
creatorsignal signal @MrBeast --json
creatorsignal signal @MKBHD --brief
creatorsignal signal "AI coding agents" --include-x --json
creatorsignal evidence showcase_mrbeast --json
creatorsignal brief showcase_mrbeast
creatorsignal skills install
creatorsignal billing checkout               # Defaults to starter_pack ($9 / 400 non-expiring credits)
creatorsignal billing checkout growth_pack   # $29 / 1,500 non-expiring credits
creatorsignal billing checkout creator_pro   # $39/mo / 3,000 monthly credits
creatorsignal billing activate
```

## 6. Locked Pricing Lineup & Credit Firewall
- **Free Trial (`cs_trial_*`)**: **60 non-expiring credits** (`$0`, no card; 1 test scan + 1 complete `10+40` custom report; `include_x: true` hard-blocked with `HTTP 402`).
- **Starter Pack (Default, `starter_pack`)**: **$9.00** one-time -> **400 non-expiring credits** (`cs_paid_*`).
- **Growth Pack (`growth_pack`)**: **$29.00** one-time -> **1,500 non-expiring credits** (`cs_paid_*`).
- **Pro Subscription (`creator_pro`)**: **$39.00/mo** recurring -> **3,000 credits/month** (`cs_pro_*`).
- Failed upstream fetches or empty purity-verified results are **atomically refunded (`0` credits charged)**.
