# Changelog

All notable changes to `Weelkit/aeo-skill` are documented here.

## [1.0.0] - 2026-12-18

### Added
- Initial public release of `weelkit-aeo` (`skills/weelkit-aeo/SKILL.md`), compatible with Claude Code, Cursor, OpenAI Codex, Antigravity, Windsurf, and OpenClaw (`npx skills add Weelkit/aeo-skill` and Claude Code marketplace).
- 11 zero-dependency Python 3.9+ stdlib scripts (`readiness_check.py`, `site_crawl.py`, `prompt_research.py`, `entity_check.py`, `record_run.py`, `analyze_retrieval.py`, `page_compare.py`, `offsite_intel.py`, `generate_assets.py`, `build_report.py`, `diff_snapshots.py`) plus shared `_aeo_common.py`.
- Optional local headful incognito Playwright runner (`browser_capture.py`) alongside the zero-install Agent-Native Browser Capture Protocol and `aeo/paste-pack.md` fallback.
- Six practitioner reference guides (`references/`) and deterministic unit test suite (`scripts/tests/test_scripts.py`) with GitHub Actions CI across Python 3.11, 3.12, and 3.13.
