<!-- mcp-name: io.github.hendrixAIDev/creatorsignal -->

# `creatorsignal-mcp` (MIT)

Cross-silo creator & topic intelligence **CLI**, **MCP Server**, and **Agent Skills** powered by the CreatorSignal B2A API (YouTube videos & viewer comments × Google News RSS × Hacker News × Apple Podcasts × Wikipedia × optional bounded X Discourse) — starting with **60 free non-expiring trial credits**, **$9 / $29 non-expiring credit packs**, and **$39/mo Pro subscription**.

## Quickstart

```bash
# Run via uvx without global install
uvx creatorsignal-mcp --version

# GitHub fallback (if PyPI mirror is unavailable)
uvx --from git+https://github.com/hendrixAIDev/creatorsignal-mcp creatorsignal-mcp --version

# 1. Mint a 60-credit non-expiring free trial key (zero credit card)
uvx --from creatorsignal-mcp creatorsignal billing trial

# Already minted a key on https://creatorsignal.pages.dev? Save it locally (0600 vault):
uvx --from creatorsignal-mcp creatorsignal billing set-key cs_trial_...

# 2. Replay the verified @MrBeast 3-model consensus showcase (0 credits)
creatorsignal signal @MrBeast --json
creatorsignal evidence showcase_mrbeast --json
creatorsignal brief showcase_mrbeast

# 3. Scan any creator or topic across free silos (10 credits) + Stage-2 AI brief (+40 credits)
creatorsignal signal "AI coding agents" --brief

# 4. Upgrade with zero-copy-paste Stripe Checkout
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

Or add directly in Claude Code:

```bash
claude mcp add creatorsignal -- uvx creatorsignal-mcp
```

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
