#!/usr/bin/env python3
"""Open-Source Backlink & Directory Matcher (Zero API Keys, Python 3 Stdlib).

Fetches the MIT-licensed Startup Launch List dataset (1,750+ categorized
directories with Domain Rating, Dofollow/Nofollow, and Free/Paid pricing)
from GitHub (`volodstaimi/Startup-Launch-List`), caches it locally in
`aeo/raw/directories-cache.json`, and builds a ranked, niche-matched
submission shortlist by combining:
  1. Category fit derived from `aeo/site-profile.json`
  2. Domain Rating (DR), Dofollow status, and Free/Freemium pricing
  3. Live AI-citation boost: prioritizes directories already appearing in
     `aeo/data/citations.json` for your buyer prompts
  4. Existing-backlink exclusion: automatically skips directories you already
     have a backlink from in `aeo/data/backlinks.json` (when DataForSEO is set)

Outputs:
  - `aeo/data/directory_targets.json`      (powers aeo/report.html)
  - `aeo/offsite/backlink-directories.csv` (spreadsheet-ready shortlist)
  - `aeo/offsite/backlink-directories.md`  (ranked list + grounded submission kit)
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from _aeo_common import (
    ensure_workspace,
    fetch_url,
    normalize_domain,
    now_iso,
    read_json,
    write_json,
)

DIRECTORY_SOURCE_URL = (
    "https://raw.githubusercontent.com/volodstaimi/Startup-Launch-List/main/data/directories.json"
)
DIRECTORY_SOURCE_REPO = "https://github.com/volodstaimi/Startup-Launch-List"
CACHE_TTL_SECONDS = 7 * 24 * 3600


def clean_category(raw: str) -> str:
    """Strip leading emojis/symbols so category names match cleanly."""
    s = re.sub(r"^[^\w]+", "", (raw or "").strip())
    return re.sub(r"\s+", " ", s).strip() or "Other"


def infer_target_categories(profile: Dict[str, Any], override_category: str = "") -> Set[str]:
    """Infer matching directory categories from site-profile.json category/summary/facts."""
    text = " ".join([
        override_category or "",
        str(profile.get("category") or ""),
        str(profile.get("summary") or ""),
        str(profile.get("audience") or ""),
        " ".join(str(f) for f in (profile.get("facts") or [])),
    ]).lower()

    cats: Set[str] = {
        "Review Directory",
        "Software Directory",
        "Startup Directory",
        "Community",
    }
    if any(k in text for k in ("ai", "llm", "agent", "aeo", "geo", "gpt", "machine learning", "copilot", "automation")):
        cats.add("AI Directory")
    if any(k in text for k in ("plugin", "extension", "chrome", "shopify", "wordpress", "slack app", "zapier", "n8n", "marketplace")):
        cats.add("SaaS Marketplace")
    if any(k in text for k in ("api", "sdk", "developer", "devtool", "open source", "open-source", "cli", "mcp")):
        cats.add("API Marketplace")
    if any(k in text for k in ("design", "ui", "ux", "figma", "brand", "creative", "template", "icon", "font")):
        cats.add("Design Directory")
    if any(k in text for k in ("press", "news", "launch", "media", "startup")):
        cats.add("Press Coverage")
    return cats


def load_directory_catalog(
    ws: Path,
    *,
    input_file: Optional[Path] = None,
    refresh: bool = False,
) -> Tuple[List[Dict[str, Any]], str]:
    """Load directory catalog from custom file, local cache, or live GitHub JSON."""
    if input_file:
        raw = json.loads(input_file.read_text(encoding="utf-8"))
        items = raw if isinstance(raw, list) else (raw.get("directories") or raw.get("data") or [])
        return (items, str(input_file))

    cache_path = ws / "raw" / "directories-cache.json"
    if not refresh and cache_path.is_file():
        age = time.time() - cache_path.stat().st_mtime
        if age < CACHE_TTL_SECONDS:
            cached = read_json(cache_path, None)
            if isinstance(cached, list) and cached:
                return (cached, f"cache ({cache_path})")

    resp = fetch_url(DIRECTORY_SOURCE_URL, headers={"Accept": "application/json"}, timeout=20.0, max_bytes=4_000_000)
    if resp.status != 200:
        # Fall back to stale cache if offline
        if cache_path.is_file():
            cached = read_json(cache_path, None)
            if isinstance(cached, list) and cached:
                return (cached, f"stale cache ({cache_path})")
        raise RuntimeError(f"Could not fetch directory catalog ({resp.status}: {resp.error})")

    raw = json.loads(resp.text)
    items = raw if isinstance(raw, list) else (raw.get("directories") or raw.get("data") or [])
    if not isinstance(items, list) or not items:
        raise RuntimeError("Directory catalog returned empty or invalid JSON.")
    write_json(cache_path, items)
    return (items, DIRECTORY_SOURCE_URL)


def match_directories(
    workspace_dir: str | Path,
    *,
    input_file: Optional[Path] = None,
    refresh: bool = False,
    min_dr: int = 40,
    pricing_filter: Optional[Set[str]] = None,
    dofollow_only: bool = False,
    explicit_categories: Optional[List[str]] = None,
    all_categories: bool = False,
    include_existing: bool = False,
    limit: int = 50,
    category_hint: str = "",
) -> Dict[str, Any]:
    ws = ensure_workspace(workspace_dir)
    profile = read_json(ws / "site-profile.json", {}) or {}
    citations = read_json(ws / "data" / "citations.json", {}) or {}
    backlinks = read_json(ws / "data" / "backlinks.json", {}) or {}
    readiness = read_json(ws / "readiness.json", {}) or {}

    items, source_used = load_directory_catalog(ws, input_file=input_file, refresh=refresh)

    # Index domains AI engines actually cited in this workspace
    ai_cited_domains: Dict[str, int] = {}
    for d in (citations.get("domains") or []):
        dom = normalize_domain(d.get("domain") or "")
        if dom:
            ai_cited_domains[dom] = int(d.get("citations") or 0)

    # Index domains we already have backlinks from (when DataForSEO backlinks were run)
    existing_domains: Set[str] = set()
    for grp in ("quality_referring_domains", "noise_referring_domains"):
        for rd in (backlinks.get(grp) or []):
            dom = normalize_domain(rd.get("domain") or "")
            if dom:
                existing_domains.add(dom)
    own_domain = normalize_domain(profile.get("domain") or readiness.get("domain") or "")
    if own_domain:
        existing_domains.add(own_domain)

    # Determine target categories
    if all_categories:
        target_cats: Optional[Set[str]] = None
    elif explicit_categories:
        target_cats = {clean_category(c).lower() for c in explicit_categories if c.strip()}
    else:
        target_cats = {c.lower() for c in infer_target_categories(profile, category_hint)}

    allowed_pricing = pricing_filter or {"free", "freemium"}

    matched: List[Dict[str, Any]] = []
    skipped_existing = 0
    seen_domains: Set[str] = set()

    for raw_item in items:
        if not isinstance(raw_item, dict):
            continue
        url = str(raw_item.get("url") or "").strip()
        name = str(raw_item.get("name") or "").strip()
        if not url or not name:
            continue
        dom = normalize_domain(url)
        if not dom or dom in seen_domains:
            continue
        seen_domains.add(dom)

        already_linked = dom in existing_domains
        if already_linked and not include_existing:
            skipped_existing += 1
            continue

        cat_clean = clean_category(str(raw_item.get("category") or ""))
        dr_val = raw_item.get("domain_rating")
        try:
            dr = int(round(float(dr_val))) if dr_val is not None and str(dr_val).strip() != "" else 0
        except (TypeError, ValueError):
            dr = 0

        link_type = str(raw_item.get("link_type") or "Unknown").strip()
        pricing = str(raw_item.get("pricing") or "Unknown").strip()
        desc = str(raw_item.get("description") or "").strip()
        ai_cites = ai_cited_domains.get(dom, 0)
        ai_cited_in_niche = ai_cites > 0

        # Filter by category (always keep directories AI is actively citing in this niche!)
        if target_cats is not None and cat_clean.lower() not in target_cats and not ai_cited_in_niche:
            continue
        # Filter by DR (always keep AI-cited directories even if DR is missing)
        if dr < min_dr and not ai_cited_in_niche:
            continue
        # Filter by dofollow if strict flag requested
        if dofollow_only and link_type.lower() != "dofollow":
            continue
        # Filter by pricing (keep unknown only when AI-cited)
        p_low = pricing.lower()
        if allowed_pricing and p_low not in allowed_pricing and not ai_cited_in_niche:
            continue

        # Composite priority score: DR + AI citation proof + Dofollow + Free/Freemium + Review/AI/Software weight
        score = float(dr)
        if ai_cited_in_niche:
            score += 30.0 + min(ai_cites * 2.0, 15.0)
        if link_type.lower() == "dofollow":
            score += 12.0
        if p_low == "free":
            score += 8.0
        elif p_low == "freemium":
            score += 4.0
        if cat_clean in ("Review Directory", "AI Directory", "Software Directory", "SaaS Marketplace"):
            score += 6.0

        matched.append({
            "name": name,
            "domain": dom,
            "url": url,
            "domain_rating": dr,
            "link_type": link_type,
            "pricing": pricing,
            "category": cat_clean,
            "description": desc,
            "ai_cited_in_niche": ai_cited_in_niche,
            "ai_citation_count": ai_cites,
            "already_linked": already_linked,
            "priority_score": round(score, 1),
        })

    matched.sort(key=lambda x: (-x["priority_score"], -x["domain_rating"], x["name"].lower()))
    shortlist = matched[: max(1, limit)]

    # Build grounded submission kit from site-profile.json (zero fabricated claims)
    brand = profile.get("brand") or own_domain or "Your Brand"
    origin = f"https://{own_domain}" if own_domain else ""
    summary = profile.get("summary") or (readiness.get("meta") or {}).get("meta_description") or ""
    facts = profile.get("facts") or []
    price_str = (
        f"Starts at {profile.get('starting_price')} {profile.get('currency', 'USD')}"
        if profile.get("starting_price") is not None
        else "See live pricing page"
    )
    kit = {
        "brand": brand,
        "website": origin,
        "category": profile.get("category") or category_hint or "",
        "one_liner": summary[:120],
        "short_description": summary,
        "key_facts": facts,
        "pricing_summary": price_str,
        "same_as": profile.get("same_as") or [],
    }

    result = {
        "generated_at": now_iso(),
        "source_repo": DIRECTORY_SOURCE_REPO,
        "source_used": source_used,
        "catalog_total": len(items),
        "filters": {
            "min_dr": min_dr,
            "pricing": sorted(allowed_pricing),
            "dofollow_only": dofollow_only,
            "categories": sorted(target_cats) if target_cats is not None else ["all"],
        },
        "skipped_already_linked": skipped_existing,
        "total_matched": len(matched),
        "shortlist_count": len(shortlist),
        "ai_cited_matches": sum(1 for x in shortlist if x["ai_cited_in_niche"]),
        "submission_kit": kit,
        "directories": shortlist,
    }

    # Write JSON for build_report.py
    write_json(ws / "data" / "directory_targets.json", result)

    # Write CSV shortlist
    csv_path = ws / "offsite" / "backlink-directories.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([
            "rank", "priority_score", "name", "domain", "url", "domain_rating",
            "link_type", "pricing", "category", "ai_cited_in_niche", "ai_citation_count", "description",
        ])
        for idx, d in enumerate(shortlist, 1):
            w.writerow([
                idx, d["priority_score"], d["name"], d["domain"], d["url"], d["domain_rating"],
                d["link_type"], d["pricing"], d["category"], d["ai_cited_in_niche"], d["ai_citation_count"], d["description"],
            ])

    # Write Markdown playbook + submission kit
    md_lines = [
        f"# High-Authority Backlink & Directory Shortlist for {brand}",
        f"_Generated {result['generated_at']} from [{DIRECTORY_SOURCE_REPO}]({DIRECTORY_SOURCE_REPO}) ({result['catalog_total']} directories indexed)_",
        "",
        "## Grounded Submission Kit (Keep Consistent Across Every Listing)",
        f"- **Product / Brand Name:** {kit['brand']}",
        f"- **Canonical URL:** {kit['website'] or '(set domain in aeo/site-profile.json)'}",
        f"- **Primary Category:** {kit['category'] or '(set category in aeo/site-profile.json)'}",
        f"- **One-Liner:** {kit['one_liner'] or '(add summary in aeo/site-profile.json)'}",
        f"- **Pricing:** {kit['pricing_summary']}",
    ]
    if kit["key_facts"]:
        md_lines.append("- **Verified Key Facts:**")
        for f in kit["key_facts"]:
            md_lines.append(f"  - {f}")
    md_lines += [
        "",
        f"## Ranked Directory Targets ({len(shortlist)} of {len(matched)} matched; {skipped_existing} already-linked skipped)",
        "",
        "| # | Directory | DR | Link | Pricing | Category | AI Cited? |",
        "| ---: | :--- | ---: | :--- | :--- | :--- | :--- |",
    ]
    for idx, d in enumerate(shortlist, 1):
        cited_cell = f"Yes ({d['ai_citation_count']}x)" if d["ai_cited_in_niche"] else "—"
        md_lines.append(
            f"| {idx} | [{d['name']}]({d['url']}) | {d['domain_rating']} | {d['link_type']} | {d['pricing']} | {d['category']} | {cited_cell} |"
        )
    md_lines += [
        "",
        "## Submission Best Practices",
        "- Prioritize **AI Cited** and **Review / Software / AI Directories** with DR 50+ first — these shape both Google authority and AI recommendations.",
        "- Keep your brand name, one-line category description, pricing, and canonical URL identical to `aeo/site-profile.json` and your homepage so AI entity resolution stays consistent.",
        "- Skip low-DR directories that demand sitewide reciprocal footer badges in exchange for a listing.",
        "",
    ]
    (ws / "offsite" / "backlink-directories.md").write_text("\n".join(md_lines), encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Match your site against 1,750+ open-source startup/SaaS/AI backlink directories.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--category", default="", help="Optional category hint (overrides/augments site-profile.json)")
    ap.add_argument("--categories", default="", help="Explicit comma-separated directory categories (e.g., 'AI Directory,Review Directory')")
    ap.add_argument("--all-categories", action="store_true", help="Include all 14 categories")
    ap.add_argument("--min-dr", type=int, default=40, help="Minimum Domain Rating (default: 40)")
    ap.add_argument("--pricing", default="free,freemium", help="Comma-separated pricing tiers: free,freemium,paid (default: free,freemium)")
    ap.add_argument("--dofollow-only", action="store_true", help="Only include Dofollow directories")
    ap.add_argument("--include-existing", action="store_true", help="Include directories already found in aeo/data/backlinks.json")
    ap.add_argument("--limit", type=int, default=40, help="Max directories in shortlist (default: 40)")
    ap.add_argument("--refresh", action="store_true", help="Force re-fetch of directories.json from GitHub")
    ap.add_argument("--input-file", default="", help="Optional local directories.json path (for offline or custom catalogs)")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    args = ap.parse_args()

    pricing_set = {p.strip().lower() for p in args.pricing.split(",") if p.strip()}
    explicit_cats = [c.strip() for c in args.categories.split(",") if c.strip()] if args.categories else None

    try:
        res = match_directories(
            args.workspace,
            input_file=Path(args.input_file) if args.input_file else None,
            refresh=args.refresh,
            min_dr=max(0, args.min_dr),
            pricing_filter=pricing_set,
            dofollow_only=args.dofollow_only,
            explicit_categories=explicit_cats,
            all_categories=args.all_categories,
            include_existing=args.include_existing,
            limit=max(1, args.limit),
            category_hint=args.category,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"Directory Matcher: {res['shortlist_count']} top targets (from {res['total_matched']} matched / {res['catalog_total']} total) | "
            f"AI-cited in niche: {res['ai_cited_matches']} | Already-linked skipped: {res['skipped_already_linked']}"
        )
        for i, d in enumerate(res["directories"][:8], 1):
            tag = " [AI CITED]" if d["ai_cited_in_niche"] else ""
            print(f"  {i:2}. {d['name']:24} DR={d['domain_rating']:3} | {d['link_type']:8} | {d['pricing']:8} | {d['category']}{tag}")
        print(f"Saved -> {Path(args.workspace) / 'offsite' / 'backlink-directories.md'} & .csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
