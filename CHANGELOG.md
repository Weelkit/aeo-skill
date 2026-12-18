# Changelog

All notable changes to `Weelkit/aeo-skill` are documented here.

## [1.2.0] - 2026-12-18

### Added
- `scripts/directory_matcher.py` — Fetches and caches the open-source MIT-licensed 1,750+ directory catalog (`volodstaimi/Startup-Launch-List`), matches relevant categories from `aeo/site-profile.json`, filters by Domain Rating / Dofollow / Free-Freemium pricing, boosts directories actually cited by AI in `aeo/data/citations.json`, automatically skips already-linked domains in `aeo/data/backlinks.json`, and generates `aeo/offsite/backlink-directories.md` (with a grounded submission kit) and `.csv`.
- Conditional High-Authority Backlink & Directory Submission Targets card in `scripts/build_report.py` (`aeo/report.html`).

## [1.1.0] - 2026-12-18

### Added
- **Local-First + Optional BYOK & MCP architecture:** All core scripts continue to work 100% free locally with zero API keys, and now seamlessly auto-detect optional keys in `aeo/.env` or connected MCP servers.
- `scripts/connectors_status.py` — Inspects active local tools and configured BYOK connectors without ever printing secret values.
- `scripts/dataforseo_enrich.py` — Pure stdlib DataForSEO connector for geo-targeted Google AI Overviews, Google AI Mode, Bing SERP, search volume, Backlinks (with quality vs. noise domain filtering), and LLM Mentions (`--dry-run` included).
- `scripts/api_visibility.py` — Pure stdlib automated web-grounded multi-engine sweep via OpenRouter (`OPENROUTER_API_KEY`) or direct OpenAI, Anthropic, Perplexity, and Gemini keys (`--dry-run` included).
- `scripts/gsc_import.py` — Imports Google Search Console CSVs or GSC/GA4 MCP exports to correlate high-impression Google rankings against AI citations and track AI referral traffic.
- Optional Serper, Brave Search, and Exa hooks in `scripts/prompt_research.py`, plus `aeo/.env` support for Open PageRank in `scripts/entity_check.py`.
- Conditional Google Search Console, Backlinks Authority, and AI Referral Traffic cards in `scripts/build_report.py` (`aeo/report.html`).
- `references/mcp-connectors.md` — Practitioner guide for official Google Analytics 4 MCP (`analytics-mcp`), official DataForSEO MCP, community Google Search Console MCP (`mcp-server-gsc`), and Cloudflare/PostHog/GitHub MCPs.

## [1.0.0] - 2026-12-18

### Added
- Initial public release of `weelkit-aeo` (`skills/weelkit-aeo/SKILL.md`), compatible with Claude Code, Cursor, OpenAI Codex, Antigravity, Windsurf, and OpenClaw (`npx skills add Weelkit/aeo-skill` and Claude Code marketplace).
- 11 zero-dependency Python 3.9+ stdlib scripts (`readiness_check.py`, `site_crawl.py`, `prompt_research.py`, `entity_check.py`, `record_run.py`, `analyze_retrieval.py`, `page_compare.py`, `offsite_intel.py`, `generate_assets.py`, `build_report.py`, `diff_snapshots.py`) plus shared `_aeo_common.py`.
- Optional local headful incognito Playwright runner (`browser_capture.py`) alongside the zero-install Agent-Native Browser Capture Protocol and `aeo/paste-pack.md` fallback.
- Six practitioner reference guides (`references/`) and deterministic unit test suite (`scripts/tests/test_scripts.py`) with GitHub Actions CI across Python 3.11, 3.12, and 3.13.
