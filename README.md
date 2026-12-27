<!-- mcp-name: io.github.hendrixAIDev/creatorsignal -->

# `creatorsignal-mcp` (MIT)

Cross-silo creator, brand, and topic intelligence **CLI**, **MCP Server**, and **Agent Skills** powered by the [CreatorSignal B2A API](https://creatorsignal.pages.dev) (YouTube, Google News RSS, Hacker News, Apple Podcasts, Wikipedia, and optional bounded X Discourse) with 100% primary-URL citation verification and zero-copy-paste Stripe billing.

- **Website & Credit Schedule:** [https://creatorsignal.pages.dev](https://creatorsignal.pages.dev)
- **Agent Quickstart (`agent-quickstart.md`):** [https://creatorsignal.pages.dev/agent-quickstart.md](https://creatorsignal.pages.dev/agent-quickstart.md)
- **Glama MCP Directory:** [https://glama.ai/mcp/servers/hendrixAIDev/creatorsignal-mcp](https://glama.ai/mcp/servers/hendrixAIDev/creatorsignal-mcp)

---

## Quickstart (Zero Install via `uvx`)

```bash
# Check CLI & MCP server version without global install
uvx creatorsignal-mcp --version

# Or install into your environment
pip install creatorsignal-mcp

# 1. Mint a 60-credit non-expiring free trial key (no credit card required)
creatorsignal billing trial

# 2. Replay the verified @MrBeast 3-model consensus showcase (0 credits)
creatorsignal signal @MrBeast --json
creatorsignal evidence showcase_mrbeast --json

# 3. Scan any creator or topic across free silos (10 credits) + Stage-2 AI brief (40 credits)
creatorsignal signal "AI coding agents" --brief --json

# 4. Upgrade with zero-copy-paste Stripe Checkout (auto-opens browser & activates key)
creatorsignal billing checkout               # $9 (default) — 400 non-expiring credits (starter_pack)
creatorsignal billing checkout growth_pack   # $29 — 1,500 non-expiring credits
creatorsignal billing checkout creator_pro   # $39/mo — 3,000 monthly credits
creatorsignal billing activate
```

## MCP Configuration (Claude Code / Cursor / Codex)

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

## Included MCP Tools (8 Tools)

| Tool | Credits | Purpose |
| --- | ---: | --- |
| `claim_free_trial` | 0 | Mint a 60-credit non-expiring salted-IP `cs_trial_*` key into `~/.creatorsignal/credentials.json` |
| `scan_creator_signal` | 0 / 10 / 150 | Multi-silo creator scan (`@MrBeast` showcase = 0; standard = 10; paid `include_x=true` = 150, cap `<=100` X posts) |
| `scan_topic_signal` | 0 / 10 / 150 | Cross-silo topic/trend corroboration across YouTube, News, HN, Podcasts, Wiki, and optional X |
| `get_signal_evidence` | 0 | Retrieve verified primary-URL excerpts, source IDs, purity flags, and corroboration counts |
| `generate_signal_brief` | 40 | Stage-2 structured brief (`audience_demand` vs `production_fit` sponsors, gaps, polarity, hooks) |
| `create_payment_link` | 0 | Auto-open Stripe Checkout (`starter_pack` $9 default, `growth_pack` $29, `creator_pro` $39/mo) & auto-activate |
| `activate_paid_key` | 0 | Redeem pending Stripe Checkout session into local vault (masked key previews only) |
| `get_billing_status` | 0 | Inspect active tier, masked key preview, pending checkouts, and live credit balance |

## Included Agent Skills (`skills/`)

- [`skills/creator-sponsor-intel/SKILL.md`](skills/creator-sponsor-intel/SKILL.md) — Audience-demand vs production-fit sponsor discovery with primary quote links
- [`skills/comment-gap-ideation/SKILL.md`](skills/comment-gap-ideation/SKILL.md) — Unanswered viewer questions & retention/comment friction mining
- [`skills/topic-radar/SKILL.md`](skills/topic-radar/SKILL.md) — Cross-silo topic/trend corroboration across YouTube, News, HN, and X
- [`skills/brand-sentiment-audit/SKILL.md`](skills/brand-sentiment-audit/SKILL.md) — Creator/brand trust drivers vs risk polarities

## Pricing & Zero-Waste Refund Guarantee

- **Free Trial (`cs_trial_*`)**: **60 non-expiring credits** (`$0`, no card; 1 test scan + 1 complete `10+40` custom report; paid X enrichment gated to paid plans).
- **Starter Pack (`starter_pack`, Default)**: **$9.00** one-time -> **400 non-expiring credits**.
- **Growth Pack (`growth_pack`)**: **$29.00** one-time -> **1,500 non-expiring credits**.
- **Pro Subscription (`creator_pro`)**: **$39.00/mo** recurring -> **3,000 monthly credits**.
- Failed upstream fetches or empty purity-verified results are **atomically refunded (`0` credits charged)**.

## License

MIT — see [LICENSE](LICENSE).
