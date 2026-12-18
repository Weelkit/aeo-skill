#!/usr/bin/env python3
"""Raw AI Search Retrieval JSON Analyzer (ChatGPT, Perplexity, Gemini).

Parses raw conversation/search network JSON files (for example ChatGPT's
`/backend-api/conversation/<id>` JSON copied from Chrome DevTools or saved by
browser capture) to deterministically extract:
  1. Hidden search fan-out queries the AI actually searched
  2. Every URL retrieved by web grounding vs. actually cited vs. dropped
  3. Your own pages that were retrieved and then DROPPED (plus exact winner URLs)
  4. Winning content formats (`comparison_page`, `pricing_page`, `community_or_video`, etc.)
  5. Per-domain retrieval-to-citation conversion rates

Saves structured intelligence to `aeo/data/retrieval.json`.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from _aeo_common import (
    canonicalize_url,
    classify_citation_channel,
    classify_content_format,
    ensure_workspace,
    is_same_site,
    normalize_domain,
    now_iso,
    read_json,
    write_json,
)


def _walk_extract(obj: Any, queries: List[str], retrieved: List[Dict[str, str]], cited: List[Dict[str, str]]) -> None:
    """Recursively extract search queries, retrieved search results, and final citations across ChatGPT/Perplexity/Gemini JSON schemas."""
    if isinstance(obj, list):
        for item in obj:
            _walk_extract(item, queries, retrieved, cited)
        return
    if not isinstance(obj, dict):
        return

    # 1. Search fan-out queries (ChatGPT metadata.search_model_queries, tool args, Perplexity queries, Gemini webSearchQueries)
    for qkey in ("search_model_queries", "queries", "webSearchQueries", "search_queries"):
        val = obj.get(qkey)
        if isinstance(val, dict) and isinstance(val.get("queries"), list):
            for q in val["queries"]:
                if isinstance(q, str) and q.strip():
                    queries.append(q.strip())
        elif isinstance(val, list):
            for q in val:
                if isinstance(q, str) and q.strip():
                    queries.append(q.strip())
                elif isinstance(q, dict) and isinstance(q.get("q") or q.get("query"), str):
                    queries.append((q.get("q") or q.get("query")).strip())

    # Single query field on search tool payloads
    if isinstance(obj.get("query"), str) and any(k in obj for k in ("search", "results", "entries", "recency", "domains", "type")):
        q = obj["query"].strip()
        if 3 <= len(q) <= 220:
            queries.append(q)

    # 2. Retrieved search results (ChatGPT search_result_groups / entries, groundingChunks, web_results)
    for rkey in ("search_result_groups", "entries", "web_results", "groundingChunks", "retrieved_urls", "sources"):
        val = obj.get(rkey)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    # ChatGPT search_result_groups wraps {domain, entries: [{url, title, snippet}]}
                    if isinstance(item.get("entries"), list):
                        for sub in item["entries"]:
                            if isinstance(sub, dict) and isinstance(sub.get("url"), str):
                                retrieved.append({"url": sub["url"], "title": str(sub.get("title") or "")})
                    # Gemini groundingChunks wraps {web: {uri, title}}
                    elif isinstance(item.get("web"), dict) and isinstance(item["web"].get("uri"), str):
                        retrieved.append({"url": item["web"]["uri"], "title": str(item["web"].get("title") or "")})
                    elif isinstance(item.get("url") or item.get("uri"), str):
                        retrieved.append({
                            "url": str(item.get("url") or item.get("uri")),
                            "title": str(item.get("title") or item.get("name") or ""),
                        })

    # 3. Explicitly cited references (ChatGPT content_references, citations, safe_urls, annotations)
    for ckey in ("content_references", "citations", "cited_urls", "annotations"):
        val = obj.get(ckey)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.startswith("http"):
                    cited.append({"url": item, "title": ""})
                elif isinstance(item, dict):
                    if isinstance(item.get("items"), list):
                        for sub in item["items"]:
                            if isinstance(sub, dict) and isinstance(sub.get("url"), str):
                                cited.append({"url": sub["url"], "title": str(sub.get("title") or "")})
                    elif isinstance(item.get("url_citation"), dict) and isinstance(item["url_citation"].get("url"), str):
                        uc = item["url_citation"]
                        cited.append({"url": uc["url"], "title": str(uc.get("title") or "")})
                    elif isinstance(item.get("url") or item.get("uri"), str):
                        cited.append({
                            "url": str(item.get("url") or item.get("uri")),
                            "title": str(item.get("title") or ""),
                        })

    # ChatGPT metadata.citations or safe_urls
    if isinstance(obj.get("safe_urls"), list):
        for u in obj["safe_urls"]:
            if isinstance(u, str) and u.startswith("http"):
                cited.append({"url": u, "title": ""})

    for v in obj.values():
        if isinstance(v, (dict, list)):
            _walk_extract(v, queries, retrieved, cited)


def analyze_retrieval_files(paths: List[Path], own_domain: str = "") -> Dict[str, Any]:
    dom = normalize_domain(own_domain)
    query_counts: collections.Counter[str] = collections.Counter()
    retrieved_by_url: Dict[str, Dict[str, Any]] = {}
    cited_by_url: Dict[str, Dict[str, Any]] = {}
    domain_stats: Dict[str, Dict[str, Any]] = {}
    dropped_own: Dict[str, Dict[str, Any]] = {}
    files_parsed = 0
    errors: List[str] = []

    for p in paths:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{p.name}: {exc}")
            continue
        files_parsed += 1
        raw_q: List[str] = []
        raw_ret: List[Dict[str, str]] = []
        raw_cit: List[Dict[str, str]] = []
        _walk_extract(data, raw_q, raw_ret, raw_cit)

        # Deduplicate within a single file/conversation
        file_queries = list(dict.fromkeys(q for q in raw_q if q))
        for q in file_queries:
            query_counts[q] += 1

        file_cited: Dict[str, str] = {}
        for item in raw_cit:
            c = canonicalize_url(item["url"])
            if c and c not in file_cited:
                file_cited[c] = item.get("title", "")

        file_ret: Dict[str, str] = {}
        for item in raw_ret:
            c = canonicalize_url(item["url"])
            if c and c not in file_ret:
                file_ret[c] = item.get("title", "")

        # Every cited URL was also retrieved
        for c, t in file_cited.items():
            file_ret.setdefault(c, t)

        for c, t in file_ret.items():
            d = normalize_domain(c)
            ch, sub = classify_citation_channel(c)
            fmt = classify_content_format(c, t)
            own_flag = is_same_site(c, dom)

            rentry = retrieved_by_url.setdefault(c, {
                "url": c, "domain": d, "title": t, "channel": ch, "subchannel": sub,
                "format": fmt, "is_own_site": own_flag, "retrieved_count": 0, "cited_count": 0,
            })
            rentry["retrieved_count"] += 1
            if not rentry["title"] and t:
                rentry["title"] = t

            ds = domain_stats.setdefault(d, {
                "domain": d, "is_own_site": own_flag, "retrieved": 0, "cited": 0, "dropped": 0,
            })
            ds["retrieved"] += 1

            if c in file_cited:
                rentry["cited_count"] += 1
                ds["cited"] += 1
                centry = cited_by_url.setdefault(c, {
                    "url": c, "domain": d, "title": t or file_cited[c], "channel": ch,
                    "subchannel": sub, "format": fmt, "is_own_site": own_flag, "cite_count": 0,
                })
                centry["cite_count"] += 1
            else:
                ds["dropped"] += 1
                if own_flag:
                    dp = dropped_own.setdefault(c, {
                        "url": c,
                        "title": t,
                        "drop_count": 0,
                        "source_files": [],
                        "beaten_by_urls": [],
                    })
                    dp["drop_count"] += 1
                    if p.name not in dp["source_files"]:
                        dp["source_files"].append(p.name)
                    for winner_u in list(file_cited.keys())[:5]:
                        if not is_same_site(winner_u, dom) and winner_u not in dp["beaten_by_urls"]:
                            dp["beaten_by_urls"].append(winner_u)

    # Winning formats among cited URLs
    fmt_counts: collections.Counter[str] = collections.Counter()
    for c in cited_by_url.values():
        fmt_counts[c["format"]] += c["cite_count"]

    dom_list = []
    for ds in domain_stats.values():
        conv = round((ds["cited"] / max(ds["retrieved"], 1)) * 100, 1)
        dom_list.append({**ds, "conversion_pct": conv})
    dom_list.sort(key=lambda x: (-x["cited"], -x["retrieved"], x["domain"]))

    winners = sorted(cited_by_url.values(), key=lambda x: (-x["cite_count"], x["domain"]))
    dropped_all = [
        r for r in retrieved_by_url.values() if r["cited_count"] == 0
    ]
    dropped_all.sort(key=lambda x: (-x["retrieved_count"], x["domain"]))

    return {
        "analyzed_at": now_iso(),
        "own_domain": dom,
        "files_parsed": files_parsed,
        "parse_errors": errors,
        "total_fanout_queries": sum(query_counts.values()),
        "top_fanout_queries": [{"query": q, "count": c} for q, c in query_counts.most_common(40)],
        "winning_formats": [{"format": f, "citations": c} for f, c in fmt_counts.most_common()],
        "domain_conversion": dom_list[:40],
        "winning_cited_urls": winners[:60],
        "dropped_own_pages": sorted(dropped_own.values(), key=lambda x: -x["drop_count"]),
        "retrieved_but_dropped_urls": dropped_all[:40],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract fan-out queries and retrieved-vs-cited URLs from ChatGPT/Gemini/Perplexity JSON.")
    ap.add_argument("inputs", nargs="+", help="JSON file(s) or directory containing exported conversation/search JSONs")
    ap.add_argument("--domain", default="", help="Your own domain (to highlight retrieved-but-dropped own pages)")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--json", action="store_true", help="Print JSON to stdout")
    args = ap.parse_args()

    ws = ensure_workspace(args.workspace)
    profile = read_json(ws / "site-profile.json", {}) or {}
    own_domain = args.domain or profile.get("domain", "")

    files: List[Path] = []
    for inp in args.inputs:
        p = Path(inp)
        if p.is_dir():
            files.extend(sorted(p.glob("*.json")))
        elif p.is_file():
            files.append(p)
    if not files:
        print("ERROR: No JSON files found in inputs.", file=sys.stderr)
        return 1

    report = analyze_retrieval_files(files, own_domain=own_domain)
    out_path = ws / "data" / "retrieval.json"
    write_json(out_path, report)

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"Retrieval Analysis: parsed {report['files_parsed']} file(s)")
        print(f"  Fan-out queries extracted: {len(report['top_fanout_queries'])} unique ({report['total_fanout_queries']} total)")
        print(f"  Cited URLs: {len(report['winning_cited_urls'])} | Retrieved-but-dropped URLs: {len(report['retrieved_but_dropped_urls'])}")
        if report["dropped_own_pages"]:
            print("  CRITICAL — Your own pages retrieved then DROPPED:")
            for dp in report["dropped_own_pages"][:5]:
                print(f"    - {dp['url']} (dropped {dp['drop_count']}x; beaten by {', '.join(dp['beaten_by_urls'][:2])})")
        print(f"Saved -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
