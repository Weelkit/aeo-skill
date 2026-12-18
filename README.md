# Weelkit Open AEO Skill

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B%20stdlib-informational.svg)](#scripts)
[![Local-First](https://img.shields.io/badge/Mode-Local--First%20%2B%20BYOK%2FMCP-brightgreen.svg)](https://weelkit.com/tools/aeo-skill)

**Local-first Answer Engine Optimization (AEO)** skill for coding agents. Works **100% free out of the box** with zero API keys, and plugs straight into your own **DataForSEO, Google Search Console, GA4 MCP, OpenRouter, or Search API** keys whenever you want deeper scale.

Compatible with **Claude Code, Cursor, OpenAI Codex, Antigravity, Windsurf, and OpenClaw**.

## Install

### Agent Skills CLI (Claude Code, Cursor, Codex, Antigravity, Windsurf, OpenClaw)
```bash
npx skills add Weelkit/aeo-skill
```

### Claude Code Marketplace
```text
/plugin marketplace add Weelkit/aeo-skill
/plugin install aeo@weelkit
```

### Direct Clone
```bash
git clone https://github.com/Weelkit/aeo-skill.git
```
Point any coding agent at [`skills/weelkit-aeo/SKILL.md`](skills/weelkit-aeo/SKILL.md).

## Quick Examples

Ask your agent:
- *"Check if `https://mysite.com` is ready for AI agents, crawl our key pages, and fix any `robots.txt`, SSR, `llms.txt`, or JSON-LD gaps."*
- *"Research 20 real unbranded buyer prompts for our product using Google, Reddit, and Hacker News."*
- *"Open an incognito browser, run our top 10 prompts on Perplexity and ChatGPT, capture every answer and cited URL into `aeo/data/`, and build `aeo/report.html`."*
- *"Run DataForSEO AI Overviews + backlinks and correlate with our Google Search Console export to find high-impression pages AI is dropping."*
- *"Compare our `/pricing` page against the top cited URLs and update our source file to close the structural gaps."*
- *"List every cited Reddit thread and review directory where our brand is missing."*

Or run scripts directly from your terminal (Python 3.9+ stdlib only):
```bash
SCRIPTS=./skills/weelkit-aeo/scripts

python3 "$SCRIPTS/connectors_status.py" --workspace aeo
python3 "$SCRIPTS/readiness_check.py" "https://example.com" --workspace aeo
python3 "$SCRIPTS/site_crawl.py" "https://example.com" --workspace aeo --max-pages 35
python3 "$SCRIPTS/prompt_research.py" --brand "Acme" --domain "example.com" --category "headless CMS" --competitors "Strapi,Sanity" --workspace aeo
python3 "$SCRIPTS/entity_check.py" --brand "Acme" --domain "example.com" --category "headless CMS" --workspace aeo
python3 "$SCRIPTS/generate_assets.py" --workspace aeo
python3 "$SCRIPTS/build_report.py" --workspace aeo   # opens standalone aeo/report.html
```

## Optional BYOK Keys & MCP Connectors

All core scripts work free locally with zero keys. Drop optional keys into `aeo/.env` (gitignored) or connect MCP servers to unlock deeper data in the same `aeo/` workspace and `aeo/report.html`:

- **DataForSEO (`DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD` or official DataForSEO MCP):** Geo-targeted Google AI Overviews, Google AI Mode, Bing SERP, monthly search volume, Backlinks authority (quality vs. noise), and LLM Mentions (`scripts/dataforseo_enrich.py`).
- **OpenRouter (`OPENROUTER_API_KEY`) or direct OpenAI / Anthropic / Perplexity / Gemini keys:** Automated web-grounded sweeps across Perplexity Sonar, ChatGPT, Claude, Gemini, Grok, DeepSeek, Meta, and Qwen (`scripts/api_visibility.py`).
- **Google Search Console (CSV export or community GSC MCP `mcp-server-gsc`):** Correlates organic clicks/impressions/rank against AI citations (`scripts/gsc_import.py`).
- **Google Analytics 4 (official Google MCP `analytics-mcp`):** Pulls real AI referral traffic (`chatgpt.com`, `perplexity.ai`, `claude.ai`, `gemini.google.com`) and conversions (`scripts/gsc_import.py --ga4-file`).
- **Serper / Brave / Exa / Open PageRank:** Auto-enriches `prompt_research.py` and `entity_check.py` when set.

See [`skills/weelkit-aeo/references/mcp-connectors.md`](skills/weelkit-aeo/references/mcp-connectors.md) for setup details.

## Scripts

| Script | Mode | What it does |
| :--- | :--- | :--- |
| [`connectors_status.py`](skills/weelkit-aeo/scripts/connectors_status.py) | Free | Shows active local tools and configured BYOK connectors (never prints secrets) |
| [`readiness_check.py`](skills/weelkit-aeo/scripts/readiness_check.py) | Free | 4-stage AI readiness audit, live 5-bot HTTP probes, WAF/Cloudflare check, search-vs-training `robots.txt`, SSR, JSON-LD, `/llms.txt`, Markdown negotiation, `/.well-known/` protocols |
| [`site_crawl.py`](skills/weelkit-aeo/scripts/site_crawl.py) | Free | Internal crawl for broken pages (4xx/5xx), redirect chains, orphans, duplicate titles/H1s, missing canonicals, `noindex` traps, thin/CSR pages |
| [`prompt_research.py`](skills/weelkit-aeo/scripts/prompt_research.py) | Free + BYOK | Mines real buyer prompts via Google/Bing/YouTube Suggest, Reddit (Pullpush fallback), and HN Algolia (+ optional Serper/Brave/Exa); outputs `prompts.json` + `paste-pack.md` |
| [`entity_check.py`](skills/weelkit-aeo/scripts/entity_check.py) | Free + BYOK | Wikidata, Wikipedia, brand name-collision risk, Common Crawl CDX coverage (+ optional free Open PageRank) |
| [`browser_capture.py`](skills/weelkit-aeo/scripts/browser_capture.py) | Free (Playwright) | Optional headful local incognito Chromium runner (`perplexity`, `chatgpt`, `google`, `bing`) |
| [`dataforseo_enrich.py`](skills/weelkit-aeo/scripts/dataforseo_enrich.py) | BYOK | Geo-targeted Google AI Overviews, AI Mode, Bing SERP, search volume, Backlinks authority, and LLM Mentions (`--dry-run` supported) |
| [`api_visibility.py`](skills/weelkit-aeo/scripts/api_visibility.py) | BYOK | Automated multi-engine web-grounded sweeps via OpenRouter or direct OpenAI/Anthropic/Perplexity/Gemini keys (`--dry-run` supported) |
| [`gsc_import.py`](skills/weelkit-aeo/scripts/gsc_import.py) | Free / MCP | Imports GSC CSVs or GSC/GA4 MCP exports to surface high-impression Google winners missing from AI and track AI referral traffic |
| [`record_run.py`](skills/weelkit-aeo/scripts/record_run.py) | Free | Normalizes all runs into `runs.jsonl`, `visibility.json`, `citations.csv`, `hallucinations.json`, `gaps.json`, and daily snapshots |
| [`analyze_retrieval.py`](skills/weelkit-aeo/scripts/analyze_retrieval.py) | Free | Extracts hidden fan-out queries, retrieved-vs-cited URLs, and retrieved-but-dropped own pages from ChatGPT/Gemini/Perplexity JSON |
| [`page_compare.py`](skills/weelkit-aeo/scripts/page_compare.py) | Free | Compares your URL side-by-side against top AI-cited winners (SSR depth, tables, pricing clarity, headings, dates, JSON-LD) |
| [`offsite_intel.py`](skills/weelkit-aeo/scripts/offsite_intel.py) | Free | Ranks cited Reddit threads (`r/...`), YouTube, LinkedIn, directories, and roundups with brand mention-gap tags into `aeo/offsite/` |
| [`directory_matcher.py`](skills/weelkit-aeo/scripts/directory_matcher.py) | Free | Fetches 1,750+ MIT-licensed directories (`volodstaimi/Startup-Launch-List`), filters by category/DR/dofollow/pricing, boosts AI-cited domains, skips already-linked domains, and builds a grounded submission kit |
| [`generate_assets.py`](skills/weelkit-aeo/scripts/generate_assets.py) | Free | Generates grounded starter `llms.txt`, `robots-ai-snippet.txt`, and Schema.org JSON-LD |
| [`build_report.py`](skills/weelkit-aeo/scripts/build_report.py) | Free | Builds self-contained interactive `aeo/report.html` (including optional GSC, Backlinks & AI Referral cards when imported) |
| [`diff_snapshots.py`](skills/weelkit-aeo/scripts/diff_snapshots.py) | Free | Compares baseline vs. latest snapshot in `aeo/snapshots/` |

## Tests

```bash
python3 -m unittest discover -s skills/weelkit-aeo/scripts/tests -v
```

## License

[MIT](LICENSE) — built by [Weelkit](https://weelkit.com). See the [quick guide](https://weelkit.com/tools/aeo-skill) or [CHANGELOG.md](CHANGELOG.md).
