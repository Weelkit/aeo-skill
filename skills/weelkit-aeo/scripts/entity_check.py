#!/usr/bin/env python3
"""Free Entity, Knowledge Graph & Corpus Coverage Checker.

Queries zero-cost public endpoints:
  1. Wikidata API (wbsearchentities) -> entity QIDs + sameAs URLs for Brand & Category
  2. Wikipedia Search API -> brand / category reference articles
  3. Common Crawl CDX Index API -> verifies whether your domain & key pages exist in public LLM web corpora
  4. Optional Free Open PageRank API (only if OPEN_PAGERANK_KEY env var is set; free 10k/day tier)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
from typing import Any, Dict, List

from _aeo_common import ensure_workspace, fetch_url, get_env, normalize_domain, now_iso, write_json

WIKI_UA = "WeelkitOpenAEOSkill/1.0 (+https://github.com/Weelkit/aeo-skill)"


def _wikidata_search(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    if not query.strip():
        return []
    params = {
        "action": "wbsearchentities",
        "search": query.strip(),
        "language": "en",
        "format": "json",
        "limit": str(limit),
    }
    url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(params)
    resp = fetch_url(url, user_agent=WIKI_UA, timeout=8.0, max_bytes=256_000)
    if resp.status != 200:
        return []
    try:
        data = json.loads(resp.text)
        out = []
        for item in (data.get("search") or []):
            qid = item.get("id") or ""
            if not qid:
                continue
            out.append({
                "id": qid,
                "label": item.get("label") or "",
                "description": item.get("description") or "",
                "url": f"https://www.wikidata.org/wiki/{qid}",
            })
        return out
    except Exception:
        return []


def _wikipedia_search(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    if not query.strip():
        return []
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query.strip(),
        "srlimit": str(limit),
        "format": "json",
    }
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)
    resp = fetch_url(url, user_agent=WIKI_UA, timeout=8.0, max_bytes=256_000)
    if resp.status != 200:
        return []
    try:
        data = json.loads(resp.text)
        hits = ((data.get("query") or {}).get("search")) or []
        out = []
        for h in hits:
            title = h.get("title") or ""
            if not title:
                continue
            slug = urllib.parse.quote(title.replace(" ", "_"))
            out.append({
                "title": title,
                "url": f"https://en.wikipedia.org/wiki/{slug}",
                "wordcount": int(h.get("wordcount") or 0),
            })
        return out
    except Exception:
        return []


def _common_crawl_coverage(domain: str, limit: int = 25) -> Dict[str, Any]:
    dom = normalize_domain(domain)
    if not dom:
        return {"checked": False, "error": "empty domain"}

    # Discover latest index dynamically from collinfo.json
    coll_resp = fetch_url("https://index.commoncrawl.org/collinfo.json", user_agent=WIKI_UA, timeout=8.0, max_bytes=512_000)
    cdx_api = "https://index.commoncrawl.org/CC-MAIN-2025-08-index"
    index_id = "CC-MAIN-2025-08"
    if coll_resp.status == 200:
        try:
            colls = json.loads(coll_resp.text)
            if isinstance(colls, list) and colls:
                cdx_api = colls[0].get("cdx-api") or cdx_api
                index_id = colls[0].get("id") or index_id
        except Exception:
            pass

    params = {
        "url": f"*.{dom}/*",
        "output": "json",
        "limit": str(limit),
        "fl": "url,status,timestamp,mime",
        "filter": "status:200",
    }
    url = cdx_api + "?" + urllib.parse.urlencode(params)
    resp = fetch_url(url, user_agent=WIKI_UA, timeout=12.0, max_bytes=512_000)
    if resp.status == 404:
        return {"checked": True, "index_id": index_id, "indexed": False, "sample_count": 0, "sample_urls": []}
    if resp.status != 200:
        return {"checked": False, "index_id": index_id, "error": f"HTTP {resp.status} ({resp.error})"}

    urls: List[str] = []
    latest_ts = ""
    for line in resp.text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            u = obj.get("url") or ""
            ts = obj.get("timestamp") or ""
            if u and u not in urls:
                urls.append(u)
            if ts > latest_ts:
                latest_ts = ts
        except Exception:
            continue
    return {
        "checked": True,
        "index_id": index_id,
        "indexed": len(urls) > 0,
        "sample_count": len(urls),
        "latest_capture_timestamp": latest_ts,
        "sample_urls": urls[:15],
    }


def _open_pagerank(domains: List[str], api_key: str) -> Dict[str, Any]:
    if not api_key or not domains:
        return {"enabled": False, "scores": {}}
    clean = list(dict.fromkeys(normalize_domain(d) for d in domains if normalize_domain(d)))[:20]
    qs = "&".join(f"domains[]={urllib.parse.quote(d)}" for d in clean)
    url = f"https://openpagerank.com/api/v1.0/getPageRank?{qs}"
    resp = fetch_url(url, headers={"API-OPR": api_key}, timeout=10.0, max_bytes=256_000)
    if resp.status != 200:
        return {"enabled": True, "error": f"HTTP {resp.status}", "scores": {}}
    try:
        data = json.loads(resp.text)
        scores = {}
        for row in (data.get("response") or []):
            d = row.get("domain")
            if d:
                scores[d] = {
                    "page_rank_decimal": row.get("page_rank_decimal"),
                    "page_rank_integer": row.get("page_rank_integer"),
                    "rank": row.get("rank"),
                }
        return {"enabled": True, "scores": scores}
    except Exception as exc:
        return {"enabled": True, "error": str(exc), "scores": {}}


def run_entity_check(
    *,
    brand: str,
    domain: str,
    category: str = "",
    competitor_domains: List[str] | None = None,
    workspace_dir: str = "aeo",
) -> Dict[str, Any]:
    dom = normalize_domain(domain)
    brand_wd = _wikidata_search(brand, limit=5)
    brand_wp = _wikipedia_search(brand, limit=5)
    cat_wd = _wikidata_search(category, limit=5) if category else []
    cat_wp = _wikipedia_search(category, limit=3) if category else []
    cc = _common_crawl_coverage(dom)

    # Detect potential brand name collision (many unrelated Wikidata/Wikipedia entities with exact same label)
    brand_low = brand.strip().lower()
    exact_collisions = [
        e for e in brand_wd
        if e["label"].strip().lower() == brand_low
    ]
    collision_risk = len(exact_collisions) >= 2

    opr_key = get_env("OPEN_PAGERANK_KEY", workspace_dir)
    all_doms = [dom] + [normalize_domain(d) for d in (competitor_domains or []) if normalize_domain(d)]
    opr = _open_pagerank(all_doms, opr_key)

    same_as_candidates = []
    if brand_wd:
        same_as_candidates.append(brand_wd[0]["url"])
    if brand_wp:
        same_as_candidates.append(brand_wp[0]["url"])

    return {
        "checked_at": now_iso(),
        "brand": brand,
        "domain": dom,
        "category": category,
        "brand_wikidata": brand_wd,
        "brand_wikipedia": brand_wp,
        "category_wikidata": cat_wd,
        "category_wikipedia": cat_wp,
        "name_collision_risk": collision_risk,
        "name_collision_note": (
            f"Multiple Wikidata entities share the exact name '{brand}'. Disambiguate your brand in <title>, H1, /llms.txt, and Organization JSON-LD description + sameAs."
            if collision_risk
            else "Low exact-label Wikidata collision risk."
        ),
        "common_crawl": cc,
        "open_pagerank": opr,
        "recommended_same_as_candidates": same_as_candidates,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Check Wikidata, Wikipedia, Common Crawl, and optional Open PageRank signals.")
    ap.add_argument("--brand", required=True, help="Brand name")
    ap.add_argument("--domain", required=True, help="Primary domain (e.g., example.com)")
    ap.add_argument("--category", default="", help="Core category term (e.g., 'headless CMS')")
    ap.add_argument("--competitor-domains", default="", help="Comma-separated competitor domains for optional Open PageRank comparison")
    ap.add_argument("--workspace", default="aeo", help="Output workspace directory (default: aeo)")
    ap.add_argument("--json", action="store_true", help="Print JSON to stdout")
    args = ap.parse_args()

    comp_doms = [d.strip() for d in args.competitor_domains.split(",") if d.strip()]
    report = run_entity_check(
        brand=args.brand,
        domain=args.domain,
        category=args.category,
        competitor_domains=comp_doms,
        workspace_dir=args.workspace,
    )

    ws = ensure_workspace(args.workspace)
    out_path = ws / "entity.json"
    write_json(out_path, report)

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        cc = report["common_crawl"]
        print(f"Entity & Corpus Audit: {report['brand']} ({report['domain']})")
        print(f"  Wikidata matches: {len(report['brand_wikidata'])} | Wikipedia matches: {len(report['brand_wikipedia'])}")
        print(f"  Name collision risk: {'HIGH' if report['name_collision_risk'] else 'low'}")
        print(f"  Common Crawl ({cc.get('index_id', '?')}): {'INDEXED' if cc.get('indexed') else 'not found in latest index'} ({cc.get('sample_count', 0)} sample URLs)")
        print(f"Saved -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
