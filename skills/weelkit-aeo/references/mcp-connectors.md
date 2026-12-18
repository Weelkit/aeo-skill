# Optional BYOK Keys & MCP Connectors (Local-First Extension Guide)

`Weelkit/aeo-skill` is **local-first**: everything works 100% free out of the box with zero API keys. Whenever you want real search volume, automated geo-targeted Google AI Overviews/AI Mode, multi-engine API sweeps, backlink authority, Google Search Console correlation, or AI referral traffic, plug in your own keys or existing MCP servers.

## Step 1: Check What Is Connected

```bash
python3 "$SKILL_SCRIPTS/connectors_status.py" --workspace aeo
```

Keys are read automatically from your shell environment or `aeo/.env` (which is listed in `.gitignore` — never commit `.env` files or print secret values).

## Step 2: Optional BYOK `.env` Template (`aeo/.env`)

Add only the keys you already use:

```env
# DataForSEO — Google AI Overviews, AI Mode, Bing SERP, Search Volume, Backlinks, LLM Mentions
DATAFORSEO_LOGIN=you@example.com
DATAFORSEO_PASSWORD=your_password

# OpenRouter — One key for web-grounded Perplexity, ChatGPT, Claude, Gemini, Grok, DeepSeek, Meta & Qwen
OPENROUTER_API_KEY=sk-or-...

# Or direct provider keys (used automatically ahead of OpenRouter when set)
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...
PERPLEXITY_API_KEY=pplx-...
GEMINI_API_KEY=...

# Live SERP / Search enrichment for prompt_research.py
SERPER_API_KEY=...
BRAVE_API_KEY=...
EXA_API_KEY=...

# Free 10k/day domain authority scores
OPEN_PAGERANK_KEY=...
```

**Cost discipline rule:** Always run `--dry-run` first and confirm call counts with the user before spending credits on `dataforseo_enrich.py` or `api_visibility.py`.

### Quick BYOK Commands

```bash
# Preview DataForSEO calls first, then run AI Overviews + Backlinks
python3 "$SKILL_SCRIPTS/dataforseo_enrich.py" --workspace aeo --modes ai_overview,backlinks --country us --limit 10 --dry-run
python3 "$SKILL_SCRIPTS/dataforseo_enrich.py" --workspace aeo --modes ai_overview,backlinks --country us --limit 10

# Preview multi-engine API sweep, then run via OpenRouter or direct keys
python3 "$SKILL_SCRIPTS/api_visibility.py" --workspace aeo --engines perplexity,chatgpt,claude,gemini --limit 10 --dry-run
python3 "$SKILL_SCRIPTS/api_visibility.py" --workspace aeo --engines perplexity,chatgpt,claude,gemini --limit 10

# Import Google Search Console CSVs (Performance -> Export -> CSV) or GA4 AI referral data
python3 "$SKILL_SCRIPTS/gsc_import.py" --workspace aeo --gsc-csv aeo/raw/Queries.csv --gsc-csv aeo/raw/Pages.csv
python3 "$SKILL_SCRIPTS/build_report.py" --workspace aeo
```

---

## Step 3: Using Connected MCP Servers Inside Your Coding Agent

If your coding agent (Claude Code, Cursor, Codex, Antigravity) already has MCP servers connected, detect and use them directly — then save normalized outputs into `aeo/data/` so `build_report.py` renders everything in one dashboard.

### 1. Official Google Analytics 4 MCP (`analytics-mcp`)
- **Repo:** `googleanalytics/google-analytics-mcp` (official Google MCP server)
- **What to pull:** Run a GA4 report over the last 30–90 days filtering `sessionSource` matching `chatgpt.com|chat.openai.com|perplexity.ai|claude.ai|gemini.google.com|copilot.microsoft.com|grok.com|deepseek.com` grouped by `sessionSource` and `landingPage`, returning `sessions` and `conversions` (`keyEvents`).
- **Feed into `aeo/`:** Save JSON rows to `aeo/raw/ga4-ai-referrals.json` and run:
  ```bash
  python3 "$SKILL_SCRIPTS/gsc_import.py" --workspace aeo --ga4-file aeo/raw/ga4-ai-referrals.json
  ```

### 2. Google Search Console MCP (Community) or Zero-Setup CSV
- Google does not currently publish an official Search Console MCP; popular open-source community servers include `ahonn/mcp-server-gsc` and `AminForou/mcp-gsc` (or users can simply export `Queries.csv` and `Pages.csv` from GSC Performance with zero setup).
- **What to pull:** Top 100 queries and top 100 pages over the last 28–90 days (`clicks`, `impressions`, `ctr`, `position`).
- **Feed into `aeo/`:** Save to `aeo/raw/gsc.json` (`{"queries": [...], "pages": [...]}`) and run:
  ```bash
  python3 "$SKILL_SCRIPTS/gsc_import.py" --workspace aeo --gsc-json aeo/raw/gsc.json
  ```
- **Why it is high leverage:** Immediately highlights pages ranking #1–#12 on Google with strong impressions that AI engines are NOT yet citing (`google_winners_not_cited_by_ai`).

### 3. Official DataForSEO MCP (`dataforseo-mcp-server`)
- **Install / Remote:** `npx dataforseo-mcp-server@latest` or `https://mcp.dataforseo.com/mcp`
- **How to use:** If the user already attached DataForSEO's MCP server to their agent, call its SERP / AI Optimization / Backlinks / Keywords tools directly instead of asking for separate `.env` credentials, and record captured AI answers via `record_run.py`.

### 4. Cloudflare, PostHog & GitHub MCPs (Optional)
- **Cloudflare MCP:** Inspect Bot Fight Mode / WAF rules if `readiness_check.py` detects 403/JS challenges on AI search bots, and verify edge headers.
- **PostHog MCP:** Pull AI-referred signups/conversions by `$referring_domain` into `aeo/raw/ga4-ai-referrals.json`.
- **GitHub MCP:** Open clean pull requests for approved AEO fixes (`robots.txt`, `/llms.txt`, JSON-LD, SSR, pricing/comparison upgrades).
