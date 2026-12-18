#!/usr/bin/env python3
"""Optional BYOK DataForSEO Enricher (Pure Python 3 Stdlib).

Requires DATAFORSEO_LOGIN (or DATAFORSEO_USERNAME) and DATAFORSEO_PASSWORD in
shell env or `aeo/.env`. Works alongside all free local scripts and feeds the
exact same `aeo/data/` workspace.

Supported modes (--modes, comma-separated):
  - ai_overview  : Geo-targeted Google AI Overviews live SERP -> runs.jsonl
  - ai_mode      : Geo-targeted Google AI Mode live SERP -> runs.jsonl
  - bing         : Geo-targeted Bing Organic / Copilot live SERP -> runs.jsonl
  - keywords     : Monthly search volume & CPC enrichment -> prompts.json
  - backlinks    : Referring domains & authority summary (with spam/noise split) -> data/backlinks.json
  - llm_mentions : DataForSEO AI Optimization LLM Mentions -> data/dfs_llm_mentions.json

Use --dry-run first to inspect exact API call counts before spending credits.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from _aeo_common import (
    append_jsonl,
    canonicalize_url,
    ensure_workspace,
    load_local_env,
    normalize_domain,
    now_iso,
    post_json,
    read_json,
    write_json,
)
from record_run import build_run_record, rebuild_aggregates

DFS_BASE = "https://api.dataforseo.com/v3"

LOCATION_CODES = {
    "us": 2840,
    "gb": 2826,
    "uk": 2826,
    "ca": 2124,
    "au": 2036,
    "de": 2276,
    "fr": 2250,
    "nl": 2528,
    "es": 2724,
    "it": 2380,
    "in": 2356,
    "sg": 2702,
    "br": 2076,
    "ng": 2566,
}

NOISE_DOMAIN_PATTERNS = (
    r"\.blogspot\.",
    r"\.wordpress\.com$",
    r"(^|\.)(top|xyz|click|gq|tk|ml|cf|ga|pw|icu|buzz|cyou)$",
    r"(seo|backlink|directory|bookmark|scraper|mirror|archive|stat|rank|whois|domaininfo|ipaddress|webstats)",
)


def is_noise_backlink_domain(domain: str, rank: int = 0) -> bool:
    d = normalize_domain(domain)
    if not d:
        return True
    if any(re.search(pat, d) for pat in NOISE_DOMAIN_PATTERNS):
        return True
    if rank is not None and rank <= 5 and len(d.split(".")) >= 3:
        return True
    return False


def _dfs_call(endpoint: str, tasks: List[Dict[str, Any]], auth: Tuple[str, str]) -> Dict[str, Any]:
    resp = post_json(f"{DFS_BASE}/{endpoint.lstrip('/')}", tasks, basic_auth=auth, timeout=45.0)
    if resp.status != 200:
        return {"error": f"HTTP {resp.status}: {resp.error or resp.text[:240]}", "tasks": []}
    try:
        return json.loads(resp.text)
    except Exception as exc:
        return {"error": f"Invalid JSON: {exc}", "tasks": []}


def extract_ai_overview_from_serp(task_result: Dict[str, Any]) -> Tuple[str, List[Dict[str, str]], List[str]]:
    """Parse Google AI Overview text, cited references, and People Also Ask from a DFS SERP result."""
    items = task_result.get("items") or []
    answer_parts: List[str] = []
    citations: List[Dict[str, str]] = []
    paa: List[str] = []

    def _collect_refs(refs: Any) -> None:
        if not isinstance(refs, list):
            return
        for ref in refs:
            if isinstance(ref, dict) and ref.get("url"):
                citations.append({"url": str(ref["url"]), "title": str(ref.get("title") or ref.get("source") or "")})

    for item in items:
        if not isinstance(item, dict):
            continue
        itype = item.get("type") or ""
        if itype in ("ai_overview", "ai_overview_expanded"):
            if item.get("markdown"):
                answer_parts.append(str(item["markdown"]))
            elif item.get("text"):
                answer_parts.append(str(item["text"]))
            _collect_refs(item.get("references"))
            for sub in (item.get("items") or []):
                if isinstance(sub, dict):
                    if sub.get("markdown"):
                        answer_parts.append(str(sub["markdown"]))
                    elif sub.get("text"):
                        answer_parts.append(str(sub["text"]))
                    _collect_refs(sub.get("references"))
        elif itype == "people_also_ask":
            for q in (item.get("items") or []):
                if isinstance(q, dict) and q.get("title"):
                    paa.append(str(q["title"]).strip())

    return ("\n\n".join(p.strip() for p in answer_parts if p.strip()), citations, list(dict.fromkeys(paa)))


def extract_ai_mode_or_bing(task_result: Dict[str, Any]) -> Tuple[str, List[Dict[str, str]]]:
    items = task_result.get("items") or []
    parts: List[str] = []
    citations: List[Dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        itype = item.get("type") or ""
        if itype in ("ai_overview", "ai_mode", "answer_box", "copilot", "organic"):
            if itype == "organic" and parts:
                continue
            txt = item.get("markdown") or item.get("text") or item.get("description") or ""
            if txt:
                parts.append(str(txt).strip())
            if item.get("url"):
                citations.append({"url": str(item["url"]), "title": str(item.get("title") or "")})
            for ref in (item.get("references") or []):
                if isinstance(ref, dict) and ref.get("url"):
                    citations.append({"url": str(ref["url"]), "title": str(ref.get("title") or "")})
            for sub in (item.get("items") or []):
                if isinstance(sub, dict):
                    if sub.get("markdown") or sub.get("text"):
                        parts.append(str(sub.get("markdown") or sub.get("text")).strip())
                    for ref in (sub.get("references") or []):
                        if isinstance(ref, dict) and ref.get("url"):
                            citations.append({"url": str(ref["url"]), "title": str(ref.get("title") or "")})
    return ("\n\n".join(p for p in parts if p), citations)


def run_backlinks_audit(domain: str, auth: Tuple[str, str], limit: int = 50) -> Dict[str, Any]:
    dom = normalize_domain(domain)
    sum_resp = _dfs_call("backlinks/summary/live", [{"target": dom, "include_subdomains": True}], auth)
    summary_res = {}
    for t in (sum_resp.get("tasks") or []):
        res_list = t.get("result") or []
        if res_list:
            summary_res = res_list[0]
            break

    dom_resp = _dfs_call(
        "backlinks/referring_domains/live",
        [{"target": dom, "include_subdomains": True, "limit": limit, "order_by": ["rank,desc"]}],
        auth,
    )
    quality: List[Dict[str, Any]] = []
    noise: List[Dict[str, Any]] = []
    for t in (dom_resp.get("tasks") or []):
        for res in (t.get("result") or []):
            for item in (res.get("items") or []):
                rd = normalize_domain(item.get("domain") or "")
                if not rd:
                    continue
                rank = int(item.get("rank") or 0)
                row = {
                    "domain": rd,
                    "rank": rank,
                    "backlinks": int(item.get("backlinks") or 0),
                    "dofollow": int(item.get("referring_links_attributes", {}).get("dofollow", 0)) if isinstance(item.get("referring_links_attributes"), dict) else 0,
                    "first_seen": item.get("first_seen") or "",
                }
                if is_noise_backlink_domain(rd, rank):
                    noise.append(row)
                else:
                    quality.append(row)

    return {
        "audited_at": now_iso(),
        "source": "dataforseo",
        "domain": dom,
        "domain_rank": int(summary_res.get("rank") or 0),
        "total_backlinks": int(summary_res.get("backlinks") or 0),
        "referring_domains_total": int(summary_res.get("referring_domains") or 0),
        "referring_main_domains": int(summary_res.get("referring_main_domains") or 0),
        "quality_domains_sampled": len(quality),
        "noise_domains_sampled": len(noise),
        "quality_referring_domains": quality,
        "noise_referring_domains": noise,
        "error": sum_resp.get("error") or dom_resp.get("error") or "",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Enrich aeo/ workspace using optional BYOK DataForSEO credentials.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument(
        "--modes",
        default="ai_overview,backlinks",
        help="Comma-separated modes: ai_overview,ai_mode,bing,keywords,backlinks,llm_mentions",
    )
    ap.add_argument("--limit", type=int, default=10, help="Max prompts to query for SERP/AI modes (default: 10)")
    ap.add_argument("--country", default="us", help="2-letter country code (default: us)")
    ap.add_argument("--lang", default="en", help="Language code (default: en)")
    ap.add_argument("--dry-run", action="store_true", help="Print planned API calls without calling DataForSEO")
    args = ap.parse_args()

    ws = ensure_workspace(args.workspace)
    env = load_local_env(ws)
    login = env.get("DATAFORSEO_LOGIN") or env.get("DATAFORSEO_USERNAME") or ""
    password = env.get("DATAFORSEO_PASSWORD") or ""

    modes = [m.strip().lower() for m in args.modes.split(",") if m.strip()]
    profile = read_json(ws / "site-profile.json", {}) or {}
    prompts_doc = read_json(ws / "prompts.json", {}) or {}
    brand = profile.get("brand") or prompts_doc.get("brand") or ""
    domain = profile.get("domain") or prompts_doc.get("domain") or ""
    aliases = profile.get("aliases") or []
    not_confused = profile.get("not_confused_with") or []
    competitors = profile.get("competitors") or prompts_doc.get("competitors") or []
    prompt_items = (prompts_doc.get("prompts") or [])[: max(1, args.limit)]
    loc_code = LOCATION_CODES.get(args.country.lower(), 2840)

    if args.dry_run:
        print(f"DRY RUN — DataForSEO enrichment for {domain or brand} (country={args.country}, location_code={loc_code}):")
        for m in modes:
            if m in ("ai_overview", "ai_mode", "bing"):
                print(f"  - {m}: {len(prompt_items)} live SERP call(s)")
            elif m == "keywords":
                print(f"  - keywords: 1 batch search_volume call for {len(prompt_items)} queries")
            elif m == "backlinks":
                print(f"  - backlinks: 2 calls (summary + referring_domains) for {domain}")
            elif m == "llm_mentions":
                print(f"  - llm_mentions: 1 live call for {domain or brand}")
        print(f"Credentials configured: {'YES' if (login and password) else 'NO (set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD in aeo/.env)'}")
        return 0

    if not login or not password:
        print(
            "DataForSEO credentials not set. Add DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD to aeo/.env or shell env.\n"
            "Tip: All core local AEO checks work free without DataForSEO.",
            file=sys.stderr,
        )
        return 2

    auth = (login, password)
    runs_added = 0

    for mode in modes:
        if mode in ("ai_overview", "ai_mode", "bing"):
            endpoint = {
                "ai_overview": "serp/google/organic/live/advanced",
                "ai_mode": "serp/google/ai_mode/live/advanced",
                "bing": "serp/bing/organic/live/advanced",
            }[mode]
            engine_label = {"ai_overview": "google_ai_overview", "ai_mode": "google_ai_mode", "bing": "bing_copilot"}[mode]
            for item in prompt_items:
                ptext = (item.get("prompt") or "").strip()
                if not ptext:
                    continue
                task: Dict[str, Any] = {
                    "keyword": ptext,
                    "location_code": loc_code,
                    "language_code": args.lang,
                }
                if mode == "ai_overview":
                    task["load_async_ai_overview"] = True
                    task["depth"] = 20
                data = _dfs_call(endpoint, [task], auth)
                if data.get("error"):
                    print(f"  [{engine_label}] error on '{ptext[:45]}': {data['error']}", file=sys.stderr)
                    continue
                result_obj = {}
                for t in (data.get("tasks") or []):
                    rlist = t.get("result") or []
                    if rlist:
                        result_obj = rlist[0]
                        break
                if mode == "ai_overview":
                    ans, cites, paa = extract_ai_overview_from_serp(result_obj)
                    status = "answered" if ans.strip() else "no_answer"
                else:
                    ans, cites = extract_ai_mode_or_bing(result_obj)
                    paa = []
                    status = "answered" if ans.strip() else "no_answer"
                rec = build_run_record(
                    prompt=ptext,
                    prompt_id=item.get("id", ""),
                    bucket=item.get("bucket", "unbranded_discovery"),
                    status=status,
                    engine=engine_label,
                    answer_text=ans,
                    brand=brand,
                    domain=domain,
                    aliases=aliases,
                    competitors=competitors,
                    not_confused_with=not_confused,
                    cited_urls=cites,
                    fanout_queries=paa[:5],
                    capture_mode="dataforseo_api",
                    incognito=True,
                )
                append_jsonl(ws / "data" / "runs.jsonl", rec)
                runs_added += 1
                print(f"  [{engine_label}] {item.get('id','')} -> status={status} mentioned={rec['brand_mentioned']} cites={len(rec['cited_urls'])}")
                time.sleep(0.2)

        elif mode == "keywords" and prompt_items:
            kw_list = [p["prompt"] for p in prompt_items if p.get("prompt")][:50]
            data = _dfs_call(
                "keywords_data/google_ads/search_volume/live",
                [{"keywords": kw_list, "location_code": loc_code, "language_code": args.lang}],
                auth,
            )
            vol_map: Dict[str, Dict[str, Any]] = {}
            for t in (data.get("tasks") or []):
                for row in (t.get("result") or []):
                    if isinstance(row, dict) and row.get("keyword"):
                        vol_map[row["keyword"].lower()] = {
                            "search_volume": row.get("search_volume"),
                            "cpc": row.get("cpc"),
                            "competition": row.get("competition"),
                        }
            for p in prompts_doc.get("prompts") or []:
                m = vol_map.get((p.get("prompt") or "").lower())
                if m:
                    p["search_volume"] = m["search_volume"]
                    p["cpc"] = m["cpc"]
            write_json(ws / "prompts.json", prompts_doc)
            print(f"Enriched {len(vol_map)} prompt(s) with DataForSEO search volume in {ws / 'prompts.json'}")

        elif mode == "backlinks" and domain:
            bl = run_backlinks_audit(domain, auth)
            write_json(ws / "data" / "backlinks.json", bl)
            print(
                f"Backlinks ({domain}): rank={bl['domain_rank']} | total={bl['total_backlinks']} | "
                f"referring_domains={bl['referring_domains_total']} | "
                f"sampled quality={bl['quality_domains_sampled']} noise={bl['noise_domains_sampled']}"
            )

        elif mode == "llm_mentions" and (domain or brand):
            target = [{"domain": normalize_domain(domain)}] if domain else [{"keyword": brand}]
            data = _dfs_call(
                "ai_optimization/llm_mentions/search/live",
                [{"target": target, "location_code": loc_code, "language_code": args.lang, "limit": 25}],
                auth,
            )
            write_json(ws / "data" / "dfs_llm_mentions.json", {"fetched_at": now_iso(), "response": data})
            print(f"Saved DataForSEO LLM Mentions -> {ws / 'data' / 'dfs_llm_mentions.json'}")

    if runs_added > 0 or "backlinks" in modes:
        rebuild_aggregates(ws)
    print(f"DataForSEO enrichment complete ({runs_added} run(s) recorded).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
