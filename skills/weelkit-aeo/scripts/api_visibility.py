#!/usr/bin/env python3
"""Optional BYOK Multi-Engine API Visibility Runner (Pure Python 3 Stdlib).

Runs prompts from `aeo/prompts.json` automatically across web-grounded LLM APIs
using either:
  - One OpenRouter key (`OPENROUTER_API_KEY`) -> Perplexity Sonar, ChatGPT, Claude,
    Gemini, Grok, DeepSeek, Meta, Qwen (all with live web search / `:online`)
  - Direct provider keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `PERPLEXITY_API_KEY`,
    `GEMINI_API_KEY`)

Feeds captured answers and extracted citation URLs straight into `aeo/data/runs.jsonl`
and rebuilds all workspace aggregates (`visibility.json`, `citations.csv`, `report.html`).
Use --dry-run first to review exact model calls before spending API credits.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any, Dict, List, Tuple

from _aeo_common import (
    append_jsonl,
    ensure_workspace,
    load_local_env,
    post_json,
    read_json,
)
from record_run import build_run_record, rebuild_aggregates

OPENROUTER_ENGINE_MODELS: Dict[str, Tuple[str, bool]] = {
    # engine_name: (model_id, needs_web_plugin)
    "perplexity": ("perplexity/sonar", False),
    "chatgpt": ("openai/gpt-4o-mini:online", False),
    "claude": ("anthropic/claude-sonnet-4:online", False),
    "gemini": ("google/gemini-2.5-flash:online", False),
    "grok": ("x-ai/grok-3-mini:online", False),
    "deepseek": ("deepseek/deepseek-chat:online", False),
    "meta": ("meta-llama/llama-4-scout:online", False),
    "qwen": ("qwen/qwen3-32b:online", False),
}


def extract_openrouter_answer_and_citations(payload: Dict[str, Any]) -> Tuple[str, List[Dict[str, str]]]:
    """Extract assistant content and URL citations from OpenRouter / Perplexity responses."""
    choices = payload.get("choices") or []
    msg = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
    content = str(msg.get("content") or "").strip()

    citations: List[Dict[str, str]] = []
    # OpenRouter / OpenAI annotations format
    for ann in (msg.get("annotations") or []):
        if isinstance(ann, dict):
            uc = ann.get("url_citation") if isinstance(ann.get("url_citation"), dict) else ann
            u = uc.get("url")
            if isinstance(u, str) and u.startswith("http"):
                citations.append({"url": u, "title": str(uc.get("title") or "")})

    # Perplexity top-level citations list
    for c in (payload.get("citations") or []):
        if isinstance(c, str) and c.startswith("http"):
            citations.append({"url": c, "title": ""})
        elif isinstance(c, dict) and isinstance(c.get("url"), str):
            citations.append({"url": c["url"], "title": str(c.get("title") or "")})

    return (content, citations)


def _call_openrouter(prompt: str, model: str, api_key: str) -> Tuple[str, List[Dict[str, str]], str]:
    resp = post_json(
        "https://openrouter.ai/api/v1/chat/completions",
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        },
        headers={
            "Authorization": f"Bearer {api_key}",
            "HTTP-Referer": "https://github.com/Weelkit/aeo-skill",
            "X-Title": "Weelkit Open AEO Skill",
        },
        timeout=55.0,
    )
    if resp.status != 200:
        return ("", [], f"HTTP {resp.status}: {resp.error or resp.text[:200]}")
    try:
        data = json.loads(resp.text)
        ans, cites = extract_openrouter_answer_and_citations(data)
        return (ans, cites, "")
    except Exception as exc:
        return ("", [], str(exc))


def _call_perplexity_direct(prompt: str, api_key: str) -> Tuple[str, List[Dict[str, str]], str]:
    resp = post_json(
        "https://api.perplexity.ai/chat/completions",
        {"model": "sonar", "messages": [{"role": "user", "content": prompt}], "temperature": 0.2},
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=45.0,
    )
    if resp.status != 200:
        return ("", [], f"HTTP {resp.status}: {resp.error or resp.text[:200]}")
    try:
        data = json.loads(resp.text)
        ans, cites = extract_openrouter_answer_and_citations(data)
        return (ans, cites, "")
    except Exception as exc:
        return ("", [], str(exc))


def _call_openai_direct(prompt: str, api_key: str) -> Tuple[str, List[Dict[str, str]], str]:
    resp = post_json(
        "https://api.openai.com/v1/responses",
        {"model": "gpt-4o-mini", "tools": [{"type": "web_search_preview"}], "input": prompt},
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=55.0,
    )
    if resp.status != 200:
        return ("", [], f"HTTP {resp.status}: {resp.error or resp.text[:200]}")
    try:
        data = json.loads(resp.text)
        parts: List[str] = []
        cites: List[Dict[str, str]] = []
        for out_item in (data.get("output") or []):
            if not isinstance(out_item, dict):
                continue
            for block in (out_item.get("content") or []):
                if isinstance(block, dict) and block.get("text"):
                    parts.append(str(block["text"]))
                for ann in (block.get("annotations") or []):
                    if isinstance(ann, dict) and isinstance(ann.get("url"), str):
                        cites.append({"url": ann["url"], "title": str(ann.get("title") or "")})
        return ("\n".join(parts).strip(), cites, "")
    except Exception as exc:
        return ("", [], str(exc))


def _call_anthropic_direct(prompt: str, api_key: str) -> Tuple[str, List[Dict[str, str]], str]:
    resp = post_json(
        "https://api.anthropic.com/v1/messages",
        {
            "model": "claude-sonnet-4-20250514",
            "max_tokens": 1024,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}],
            "messages": [{"role": "user", "content": prompt}],
        },
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        timeout=60.0,
    )
    if resp.status != 200:
        return ("", [], f"HTTP {resp.status}: {resp.error or resp.text[:200]}")
    try:
        data = json.loads(resp.text)
        parts: List[str] = []
        cites: List[Dict[str, str]] = []
        for block in (data.get("content") or []):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text"):
                parts.append(str(block["text"]))
                for c in (block.get("citations") or []):
                    if isinstance(c, dict) and isinstance(c.get("url"), str):
                        cites.append({"url": c["url"], "title": str(c.get("title") or "")})
        return ("\n".join(parts).strip(), cites, "")
    except Exception as exc:
        return ("", [], str(exc))


def _call_gemini_direct(prompt: str, api_key: str) -> Tuple[str, List[Dict[str, str]], str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    resp = post_json(
        url,
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}],
        },
        timeout=50.0,
    )
    if resp.status != 200:
        return ("", [], f"HTTP {resp.status}: {resp.error or resp.text[:200]}")
    try:
        data = json.loads(resp.text)
        cands = data.get("candidates") or []
        cand = cands[0] if cands and isinstance(cands[0], dict) else {}
        parts = [
            str(p.get("text") or "")
            for p in ((cand.get("content") or {}).get("parts") or [])
            if isinstance(p, dict) and p.get("text")
        ]
        cites: List[Dict[str, str]] = []
        gm = cand.get("groundingMetadata") or {}
        for ch in (gm.get("groundingChunks") or []):
            web = (ch.get("web") or {}) if isinstance(ch, dict) else {}
            if isinstance(web.get("uri"), str):
                cites.append({"url": web["uri"], "title": str(web.get("title") or "")})
        return ("\n".join(parts).strip(), cites, "")
    except Exception as exc:
        return ("", [], str(exc))


def main() -> int:
    ap = argparse.ArgumentParser(description="Run web-grounded AI visibility sweeps using your own OpenRouter or provider API keys.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument(
        "--engines",
        default="perplexity,chatgpt,claude,gemini",
        help="Comma-separated engines: perplexity,chatgpt,claude,gemini,grok,deepseek,meta,qwen",
    )
    ap.add_argument("--limit", type=int, default=10, help="Max prompts from aeo/prompts.json (default: 10)")
    ap.add_argument("--prompt", default="", help="Run a single ad-hoc prompt")
    ap.add_argument("--delay", type=float, default=0.5, help="Pause in seconds between calls")
    ap.add_argument("--dry-run", action="store_true", help="Print planned API calls without executing")
    args = ap.parse_args()

    ws = ensure_workspace(args.workspace)
    env = load_local_env(ws)
    profile = read_json(ws / "site-profile.json", {}) or {}
    prompts_doc = read_json(ws / "prompts.json", {}) or {}

    brand = profile.get("brand") or prompts_doc.get("brand") or ""
    domain = profile.get("domain") or prompts_doc.get("domain") or ""
    aliases = profile.get("aliases") or []
    not_confused = profile.get("not_confused_with") or []
    competitors = profile.get("competitors") or prompts_doc.get("competitors") or []

    if args.prompt.strip():
        items = [{"id": "adhoc01", "prompt": args.prompt.strip(), "bucket": "unbranded_discovery"}]
    else:
        items = (prompts_doc.get("prompts") or [])[: max(1, args.limit)]

    engines = [e.strip().lower() for e in args.engines.split(",") if e.strip() in OPENROUTER_ENGINE_MODELS]
    if not engines:
        print(f"ERROR: Choose from: {', '.join(OPENROUTER_ENGINE_MODELS.keys())}", file=sys.stderr)
        return 1

    or_key = env.get("OPENROUTER_API_KEY", "")
    direct_keys = {
        "perplexity": env.get("PERPLEXITY_API_KEY", ""),
        "chatgpt": env.get("OPENAI_API_KEY", ""),
        "claude": env.get("ANTHROPIC_API_KEY", ""),
        "gemini": env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY") or "",
    }

    if args.dry_run:
        print(f"DRY RUN — {len(items)} prompt(s) x {len(engines)} engine(s) = {len(items) * len(engines)} API calls:")
        for eng in engines:
            route = "direct key" if direct_keys.get(eng) else (f"OpenRouter ({OPENROUTER_ENGINE_MODELS[eng][0]})" if or_key else "MISSING KEY")
            print(f"  - {eng:12} -> {route}")
        return 0

    if not items:
        print("ERROR: No prompts found. Run scripts/prompt_research.py first or pass --prompt.", file=sys.stderr)
        return 1

    recorded = 0
    for item in items:
        ptext = (item.get("prompt") or "").strip()
        if not ptext:
            continue
        for eng in engines:
            ans, cites, err = "", [], ""
            mode = "byok_api"
            if eng == "perplexity" and direct_keys["perplexity"]:
                ans, cites, err = _call_perplexity_direct(ptext, direct_keys["perplexity"])
                mode = "perplexity_api"
            elif eng == "chatgpt" and direct_keys["chatgpt"]:
                ans, cites, err = _call_openai_direct(ptext, direct_keys["chatgpt"])
                mode = "openai_api"
            elif eng == "claude" and direct_keys["claude"]:
                ans, cites, err = _call_anthropic_direct(ptext, direct_keys["claude"])
                mode = "anthropic_api"
            elif eng == "gemini" and direct_keys["gemini"]:
                ans, cites, err = _call_gemini_direct(ptext, direct_keys["gemini"])
                mode = "gemini_api"
            elif or_key:
                model_id, _ = OPENROUTER_ENGINE_MODELS[eng]
                ans, cites, err = _call_openrouter(ptext, model_id, or_key)
                mode = "openrouter_api"
            else:
                print(f"  [{eng}] skipped — set OPENROUTER_API_KEY or direct provider key in aeo/.env", file=sys.stderr)
                continue

            status = "answered" if (not err and ans.strip()) else "failed"
            if err:
                print(f"  [{eng}] {item.get('id','')} error: {err}", file=sys.stderr)
            rec = build_run_record(
                prompt=ptext,
                prompt_id=item.get("id", ""),
                bucket=item.get("bucket", "unbranded_discovery"),
                status=status,
                engine=eng,
                answer_text=ans,
                brand=brand,
                domain=domain,
                aliases=aliases,
                competitors=competitors,
                not_confused_with=not_confused,
                cited_urls=cites,
                capture_mode=mode,
                incognito=True,
            )
            append_jsonl(ws / "data" / "runs.jsonl", rec)
            recorded += 1
            print(f"  [{eng}] {item.get('id','')} -> status={status} mentioned={rec['brand_mentioned']} cited={rec['brand_cited']} cites={len(rec['cited_urls'])}")
            if args.delay > 0:
                time.sleep(args.delay)

    if recorded > 0:
        rebuild_aggregates(ws)
    print(f"Done. Recorded {recorded} BYOK API run(s) into {ws / 'data' / 'runs.jsonl'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
