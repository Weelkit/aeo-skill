# Weelkit Open AEO Skill

[![CI](https://github.com/Weelkit/aeo-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Weelkit/aeo-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B%20stdlib-informational.svg)](#scripts)
[![Zero API Keys](https://img.shields.io/badge/API%20Keys-None-brightgreen.svg)](https://weelkit.com/tools/aeo-skill)

Free, local-first, zero-API-key **Answer Engine Optimization (AEO)** skill for coding agents. Works out of the box in **Claude Code, Cursor, OpenAI Codex, Antigravity, Windsurf, and OpenClaw**.

Audit technical AI readiness, crawl your site, mine real buyer prompts from free public endpoints, run clean incognito browser captures on ChatGPT, Perplexity, Google AI Overviews, and Bing Copilot, extract cited links and fan-out queries, and ship codebase fixes locally.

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
- *"Analyze the exported ChatGPT conversation JSONs in `aeo/raw/` for hidden fan-out queries and retrieved-but-dropped pages."*
- *"Compare our `/pricing` page against the top cited URLs and update our source file to close the structural gaps."*
- *"List every cited Reddit thread and review directory where our brand is missing."*

Or run any script directly from your terminal (11 core scripts use Python 3.9+ stdlib only):
```bash
SCRIPTS=./skills/weelkit-aeo/scripts

python3 "$SCRIPTS/readiness_check.py" "https://example.com" --workspace aeo
python3 "$SCRIPTS/site_crawl.py" "https://example.com" --workspace aeo --max-pages 35
python3 "$SCRIPTS/prompt_research.py" --brand "Acme" --domain "example.com" --category "headless CMS" --competitors "Strapi,Sanity" --workspace aeo
python3 "$SCRIPTS/entity_check.py" --brand "Acme" --domain "example.com" --category "headless CMS" --workspace aeo
python3 "$SCRIPTS/generate_assets.py" --workspace aeo
python3 "$SCRIPTS/build_report.py" --workspace aeo   # opens standalone aeo/report.html
```

For optional CLI incognito browser capture (if your agent does not already have a browser tool):
```bash
pip install playwright && python3 -m playwright install chromium
python3 "$SCRIPTS/browser_capture.py" --workspace aeo --engines perplexity,google,chatgpt --limit 8
```

## Scripts

| Script | What it does |
| :--- | :--- |
| [`readiness_check.py`](skills/weelkit-aeo/scripts/readiness_check.py) | 4-stage AI readiness audit, live 5-bot HTTP probes, WAF/Cloudflare check, search-vs-training `robots.txt`, SSR, JSON-LD, `/llms.txt`, Markdown negotiation, `/.well-known/` protocols |
| [`site_crawl.py`](skills/weelkit-aeo/scripts/site_crawl.py) | Internal crawl for broken pages (4xx/5xx), redirect chains, orphans, duplicate titles/H1s, missing canonicals, `noindex` traps, thin/CSR pages |
| [`prompt_research.py`](skills/weelkit-aeo/scripts/prompt_research.py) | Mines real buyer prompts via Google/Bing/YouTube Suggest, Reddit (with Pullpush fallback), and HN Algolia; outputs `prompts.json` + `paste-pack.md` |
| [`entity_check.py`](skills/weelkit-aeo/scripts/entity_check.py) | Wikidata, Wikipedia, brand name-collision risk, Common Crawl CDX coverage, optional free Open PageRank (`OPEN_PAGERANK_KEY`) |
| [`browser_capture.py`](skills/weelkit-aeo/scripts/browser_capture.py) | Optional headful local incognito Playwright runner (`perplexity`, `chatgpt`, `google`, `bing`) |
| [`record_run.py`](skills/weelkit-aeo/scripts/record_run.py) | Normalizes captured runs into `runs.jsonl`, `visibility.json`, `citations.csv`, `hallucinations.json`, `gaps.json`, and daily snapshots |
| [`analyze_retrieval.py`](skills/weelkit-aeo/scripts/analyze_retrieval.py) | Extracts hidden fan-out queries, retrieved-vs-cited URLs, and retrieved-but-dropped own pages from ChatGPT/Gemini/Perplexity JSON |
| [`page_compare.py`](skills/weelkit-aeo/scripts/page_compare.py) | Compares your URL side-by-side against top AI-cited winners (SSR depth, tables, pricing clarity, headings, dates, JSON-LD) |
| [`offsite_intel.py`](skills/weelkit-aeo/scripts/offsite_intel.py) | Ranks cited Reddit threads (`r/...`), YouTube, LinkedIn, directories, and roundups with brand mention-gap tags into `aeo/offsite/` |
| [`generate_assets.py`](skills/weelkit-aeo/scripts/generate_assets.py) | Generates grounded starter `llms.txt`, `robots-ai-snippet.txt`, and Schema.org JSON-LD |
| [`build_report.py`](skills/weelkit-aeo/scripts/build_report.py) | Builds self-contained interactive `aeo/report.html` (no server required) |
| [`diff_snapshots.py`](skills/weelkit-aeo/scripts/diff_snapshots.py) | Compares baseline vs. latest snapshot in `aeo/snapshots/` |

## Tests

```bash
python3 -m unittest discover -s skills/weelkit-aeo/scripts/tests -v
```

## Free Local Skill vs. Weelkit Cloud

Everything here is MIT licensed and works 100% locally with no Weelkit account. Need automated daily tracking across 11 AI engines, multi-country monitoring, server bot telemetry, and autonomous AEO agents? See [Weelkit Cloud](https://weelkit.com) or the [skill guide](https://weelkit.com/tools/aeo-skill).

## License

[MIT](LICENSE) — built by [Weelkit](https://weelkit.com).
