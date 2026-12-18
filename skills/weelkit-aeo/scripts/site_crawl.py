#!/usr/bin/env python3
"""Polite Local Site Crawler & Internal Link Graph Auditor (Zero API Keys).

Crawls up to --max-pages pages starting from homepage + sitemap.xml to uncover:
  - Broken internal pages & links (4xx / 5xx)
  - Redirect chains
  - Orphan pages (in sitemap with 0 internal inlinks from crawled pages)
  - Duplicate <title> and <h1> tags
  - Missing canonicals or noindex traps
  - Thin / JS-only CSR pages (< 120 words in raw HTML)
  - Missing JSON-LD per page
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Set

from _aeo_common import (
    canonicalize_url,
    ensure_workspace,
    fetch_url,
    is_html_response,
    is_same_site,
    normalize_domain,
    normalize_public_url,
    now_iso,
    parse_html_page,
    read_json,
    write_json,
)

SKIP_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".pdf",
    ".zip", ".tar", ".gz", ".mp4", ".mp3", ".webm", ".woff", ".woff2",
    ".ttf", ".css", ".js", ".xml", ".json",
)


def _is_crawlable_page_url(url: str, domain: str) -> bool:
    if not is_same_site(url, domain):
        return False
    parsed = urllib.parse.urlparse(url)
    path = (parsed.path or "/").lower()
    if any(path.endswith(ext) for ext in SKIP_EXTENSIONS):
        return False
    if any(seg in path for seg in ("/wp-admin", "/wp-json", "/cdn-cgi/", "/_next/static")):
        return False
    return True


def crawl_site(
    raw_url: str,
    *,
    max_pages: int = 35,
    delay_sec: float = 0.2,
    sitemap_seeds: List[str] | None = None,
    allow_private: bool = False,
) -> Dict[str, Any]:
    start_url = canonicalize_url(normalize_public_url(raw_url, allow_private=allow_private))
    domain = normalize_domain(start_url)

    sitemap_set: Set[str] = set()
    queue: collections.deque[str] = collections.deque([start_url])
    queued: Set[str] = {start_url}

    for sm_url in (sitemap_seeds or []):
        c = canonicalize_url(sm_url)
        if c and _is_crawlable_page_url(c, domain):
            sitemap_set.add(c)
            if c not in queued:
                queue.append(c)
                queued.add(c)

    visited: Set[str] = set()
    pages: Dict[str, Dict[str, Any]] = {}
    inlinks: Dict[str, Set[str]] = collections.defaultdict(set)
    outlinks_map: Dict[str, List[str]] = {}

    while queue and len(visited) < max_pages:
        url = queue.popleft()
        if url in visited:
            continue
        visited.add(url)

        resp = fetch_url(url, timeout=10.0, max_bytes=1_500_000)
        final_canon = canonicalize_url(resp.final_url or url)

        if resp.status == 0 or not is_html_response(resp.headers, resp.text):
            pages[url] = {
                "url": url,
                "final_url": final_canon,
                "status": resp.status,
                "error": resp.error,
                "is_html": False,
                "elapsed_ms": resp.elapsed_ms,
                "redirect_hops": len(resp.redirect_chain),
            }
            if delay_sec > 0:
                time.sleep(delay_sec)
            continue

        parsed = parse_html_page(resp.text, base_url=resp.final_url or url)
        raw_text_ratio = round((len(parsed.visible_text) / max(len(resp.text), 1)) * 100, 1)

        internal_targets: List[str] = []
        seen_out: Set[str] = set()
        for href, _ in parsed.links:
            c = canonicalize_url(href)
            if not c or c == url or c in seen_out:
                continue
            if _is_crawlable_page_url(c, domain):
                seen_out.add(c)
                internal_targets.append(c)
                inlinks[c].add(url)
                if c not in queued and len(queued) < max_pages * 3:
                    queue.append(c)
                    queued.add(c)

        outlinks_map[url] = internal_targets
        pages[url] = {
            "url": url,
            "final_url": final_canon,
            "status": resp.status,
            "is_html": True,
            "elapsed_ms": resp.elapsed_ms,
            "redirect_hops": len(resp.redirect_chain),
            "redirect_chain": resp.redirect_chain,
            "title": parsed.title,
            "meta_description": parsed.meta_description,
            "meta_robots": parsed.meta_robots,
            "canonical": canonicalize_url(parsed.canonical) if parsed.canonical else "",
            "h1": parsed.h1[:2],
            "h2_count": len(parsed.h2),
            "word_count": parsed.word_count,
            "text_to_html_ratio": raw_text_ratio,
            "json_ld_types": parsed.json_ld_types,
            "json_ld_errors": parsed.json_ld_errors,
            "tables_count": parsed.tables_count,
            "outlinks_count": len(internal_targets),
            "in_sitemap": url in sitemap_set or final_canon in sitemap_set,
        }

        if delay_sec > 0:
            time.sleep(delay_sec)

    # Attach inlink counts & detect structural issues
    broken_pages = []
    redirect_chains = []
    thin_or_csr_pages = []
    missing_canonicals = []
    noindex_pages = []
    missing_jsonld = []
    orphan_pages = []
    title_map: Dict[str, List[str]] = collections.defaultdict(list)
    h1_map: Dict[str, List[str]] = collections.defaultdict(list)

    for url, info in pages.items():
        inc = len(inlinks.get(url, set()))
        info["inlinks_count"] = inc
        status = info.get("status", 0)
        if status == 0 or status >= 400:
            broken_pages.append({"url": url, "status": status, "error": info.get("error", ""), "linked_from": sorted(inlinks.get(url, set()))[:5]})
            continue
        if info.get("redirect_hops", 0) >= 2:
            redirect_chains.append({"url": url, "hops": info["redirect_hops"], "chain": info.get("redirect_chain", [])})
        if not info.get("is_html"):
            continue

        if info["word_count"] < 120:
            thin_or_csr_pages.append({"url": url, "word_count": info["word_count"], "title": info["title"]})
        if not info["canonical"]:
            missing_canonicals.append(url)
        if "noindex" in (info.get("meta_robots") or ""):
            noindex_pages.append({"url": url, "meta_robots": info["meta_robots"], "in_sitemap": info["in_sitemap"]})
        if not info["json_ld_types"]:
            missing_jsonld.append(url)
        if url != start_url and inc == 0:
            orphan_pages.append({"url": url, "title": info["title"], "in_sitemap": info["in_sitemap"]})
        if info["title"]:
            title_map[info["title"].strip().lower()].append(url)
        if info["h1"]:
            h1_map[info["h1"][0].strip().lower()].append(url)

    duplicate_titles = [{"title": t, "urls": us} for t, us in title_map.items() if len(us) > 1]
    duplicate_h1s = [{"h1": h, "urls": us} for h, us in h1_map.items() if len(us) > 1]

    return {
        "crawled_at": now_iso(),
        "domain": domain,
        "start_url": start_url,
        "pages_crawled": len(pages),
        "summary": {
            "broken_pages": len(broken_pages),
            "redirect_chains": len(redirect_chains),
            "orphan_pages": len(orphan_pages),
            "thin_or_csr_pages": len(thin_or_csr_pages),
            "duplicate_titles": len(duplicate_titles),
            "duplicate_h1s": len(duplicate_h1s),
            "missing_canonicals": len(missing_canonicals),
            "noindex_in_sitemap": sum(1 for p in noindex_pages if p["in_sitemap"]),
            "missing_json_ld": len(missing_jsonld),
        },
        "issues": {
            "broken_pages": broken_pages,
            "redirect_chains": redirect_chains,
            "orphan_pages": orphan_pages,
            "thin_or_csr_pages": thin_or_csr_pages,
            "duplicate_titles": duplicate_titles,
            "duplicate_h1s": duplicate_h1s,
            "missing_canonicals": missing_canonicals,
            "noindex_pages": noindex_pages,
            "missing_json_ld": missing_jsonld[:30],
        },
        "pages": list(pages.values()),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Crawl internal site pages and build an AEO link-graph report.")
    ap.add_argument("url", help="Target homepage URL")
    ap.add_argument("--workspace", default="aeo", help="Output workspace directory (default: aeo)")
    ap.add_argument("--max-pages", type=int, default=30, help="Maximum pages to crawl (default: 30)")
    ap.add_argument("--delay", type=float, default=0.2, help="Polite delay between requests in seconds")
    ap.add_argument("--allow-private", action="store_true", help="Allow private/localhost URLs")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    args = ap.parse_args()

    ws = ensure_workspace(args.workspace)
    readiness = read_json(ws / "readiness.json", {})
    seeds = readiness.get("sitemap_sample_urls", []) if isinstance(readiness, dict) else []

    try:
        report = crawl_site(
            args.url,
            max_pages=max(1, min(args.max_pages, 150)),
            delay_sec=max(0.0, args.delay),
            sitemap_seeds=seeds,
            allow_private=args.allow_private,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    out_path = ws / "site-graph.json"
    write_json(out_path, report)

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        s = report["summary"]
        print(f"Site Graph Crawl: {report['domain']} ({report['pages_crawled']} pages crawled)")
        print(
            f"  Broken: {s['broken_pages']} | Orphans: {s['orphan_pages']} | "
            f"Thin/CSR: {s['thin_or_csr_pages']} | Dup Titles: {s['duplicate_titles']} | "
            f"Missing Canonical: {s['missing_canonicals']} | Missing JSON-LD: {s['missing_json_ld']}"
        )
        print(f"Saved -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
