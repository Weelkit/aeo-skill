#!/usr/bin/env python3
"""Inspect active Local-First & Optional BYOK Connectors (Never Prints Secrets).

Checks shell environment variables, `aeo/.env`, and `./.env` so both you and your
coding agent know immediately which free local engines and optional BYOK connectors
are configured.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from _aeo_common import load_local_env

CONNECTOR_SPECS: List[Dict[str, Any]] = [
    {
        "id": "dataforseo",
        "name": "DataForSEO",
        "env_all": ["DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD"],
        "alt_env_all": ["DATAFORSEO_USERNAME", "DATAFORSEO_PASSWORD"],
        "unlocks": "Geo-targeted Google AI Overviews, Google AI Mode, Bing SERP, keyword search volume, Backlinks authority, LLM Mentions (scripts/dataforseo_enrich.py)",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "env_any": ["OPENROUTER_API_KEY"],
        "unlocks": "One-key automated web-grounded visibility sweeps across Perplexity Sonar, ChatGPT, Claude, Gemini, Grok, DeepSeek, Meta & Qwen (scripts/api_visibility.py)",
    },
    {
        "id": "openai",
        "name": "OpenAI Direct",
        "env_any": ["OPENAI_API_KEY"],
        "unlocks": "Direct OpenAI Responses API with native web_search (scripts/api_visibility.py --engines openai)",
    },
    {
        "id": "anthropic",
        "name": "Anthropic Direct",
        "env_any": ["ANTHROPIC_API_KEY"],
        "unlocks": "Direct Claude Messages API with native web_search (scripts/api_visibility.py --engines claude)",
    },
    {
        "id": "perplexity",
        "name": "Perplexity Direct",
        "env_any": ["PERPLEXITY_API_KEY"],
        "unlocks": "Direct Perplexity Sonar API with citations (scripts/api_visibility.py --engines perplexity)",
    },
    {
        "id": "gemini",
        "name": "Google Gemini Direct",
        "env_any": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        "unlocks": "Direct Gemini API with Google Search grounding (scripts/api_visibility.py --engines gemini)",
    },
    {
        "id": "serper",
        "name": "Serper (Google SERP)",
        "env_any": ["SERPER_API_KEY"],
        "unlocks": "Live Google People Also Ask, Related Searches & SERP enrichment in scripts/prompt_research.py",
    },
    {
        "id": "brave",
        "name": "Brave Search API",
        "env_any": ["BRAVE_API_KEY"],
        "unlocks": "Live Brave web search results (mirrors Claude Search retrieval) in scripts/prompt_research.py",
    },
    {
        "id": "exa",
        "name": "Exa Neural Search",
        "env_any": ["EXA_API_KEY"],
        "unlocks": "Semantic discovery of high-value comparisons & Reddit threads in scripts/prompt_research.py",
    },
    {
        "id": "open_pagerank",
        "name": "Open PageRank (Free 10k/day)",
        "env_any": ["OPEN_PAGERANK_KEY"],
        "unlocks": "Domain authority scores on your site, competitors & every cited domain in entity_check.py and record_run.py",
    },
]


def inspect_connectors(workspace_dir: str | Path = "aeo") -> Dict[str, Any]:
    env = load_local_env(workspace_dir)
    ws = Path(workspace_dir)

    connectors: List[Dict[str, Any]] = []
    for spec in CONNECTOR_SPECS:
        connected = False
        if "env_all" in spec:
            connected = all(bool(env.get(k)) for k in spec["env_all"])
            if not connected and "alt_env_all" in spec:
                connected = all(bool(env.get(k)) for k in spec["alt_env_all"])
            vars_needed = spec["env_all"]
        else:
            connected = any(bool(env.get(k)) for k in spec.get("env_any", []))
            vars_needed = spec.get("env_any", [])
        connectors.append({
            "id": spec["id"],
            "name": spec["name"],
            "connected": connected,
            "env_vars": vars_needed,
            "unlocks": spec["unlocks"],
        })

    # Detect GSC / GA4 drop-in files in aeo/raw/ or aeo/data/
    gsc_csvs = sorted(str(p) for p in (ws / "raw").glob("*gsc*.csv")) if (ws / "raw").exists() else []
    gsc_imported = (ws / "data" / "gsc.json").exists()
    ga4_imported = (ws / "data" / "ai_referrals.json").exists()
    backlinks_present = (ws / "data" / "backlinks.json").exists()

    return {
        "mode": "local_first",
        "free_local_core": {
            "ready": True,
            "tools": [
                "readiness_check.py (4-stage AI readiness + live 5-bot probes)",
                "site_crawl.py (internal link graph, broken/orphan/CSR check)",
                "prompt_research.py (Google/Bing/YouTube Suggest + Reddit + HN)",
                "entity_check.py (Wikidata, Wikipedia, Common Crawl)",
                "browser_capture.py + references/browser-capture-protocol.md (incognito capture)",
                "analyze_retrieval.py (ChatGPT/Perplexity/Gemini raw JSON fan-out parser)",
                "page_compare.py, offsite_intel.py, generate_assets.py, build_report.py, diff_snapshots.py",
            ],
        },
        "byok_connectors": connectors,
        "connected_count": sum(1 for c in connectors if c["connected"]),
        "local_imports": {
            "gsc_csv_files": gsc_csvs,
            "gsc_imported": gsc_imported,
            "ga4_ai_referrals_imported": ga4_imported,
            "backlinks_imported": backlinks_present,
        },
        "mcp_tip": "If you have official Google Analytics 4 MCP (analytics-mcp), DataForSEO MCP, or a Google Search Console MCP connected to your agent, see references/mcp-connectors.md.",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Show active free local tools and optional BYOK connectors.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    args = ap.parse_args()

    info = inspect_connectors(args.workspace)
    if args.json:
        print(json.dumps(info, indent=2))
        return 0

    print("Weelkit Open AEO Skill — Local-First Connector Status")
    print("  [READY    ] Free Local Core (zero API keys required)\n")
    print("Optional BYOK Connectors (read from shell env or aeo/.env):")
    for c in info["byok_connectors"]:
        status = "CONNECTED" if c["connected"] else "not set  "
        print(f"  [{status}] {c['name']:28} ({', '.join(c['env_vars'])})")
    li = info["local_imports"]
    print(
        f"\nLocal Data Imports: GSC={'loaded' if li['gsc_imported'] else 'none'} | "
        f"Backlinks={'loaded' if li['backlinks_imported'] else 'none'} | "
        f"AI Referrals={'loaded' if li['ga4_ai_referrals_imported'] else 'none'}"
    )
    print(f"MCP Servers: {info['mcp_tip']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
