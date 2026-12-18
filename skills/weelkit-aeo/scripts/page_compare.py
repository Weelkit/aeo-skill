#!/usr/bin/env python3
"""Winning-Page vs. Your-Page Structural Comparator (Zero API Keys).

Fetches your target page and 1..4 top URLs that AI engines actually cite for
a prompt, then compares the exact extractability signals that drive citations:
  - No-JS SSR word count & text-to-HTML signal ratio
  - Heading depth (H1, H2, H3) & question-style headings
  - Structured comparison tables & bullet/numbered lists
  - Concrete verifiable data signals (pricing/currency numbers, percentages, dates)
  - Direct-answer opening lead (first ~80 words clarity)
  - Visible publish/modified freshness dates
  - Schema.org JSON-LD coverage

Outputs a concrete structural gap checklist so your coding agent knows exactly
what to improve in your source files without fluff or keyword stuffing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

from _aeo_common import (
    classify_content_format,
    ensure_workspace,
    fetch_url,
    normalize_domain,
    normalize_public_url,
    now_iso,
    parse_html_page,
    write_json,
)


def _extract_page_profile(raw_url: str, allow_private: bool = False) -> Dict[str, Any]:
    url = normalize_public_url(raw_url, allow_private=allow_private)
    resp = fetch_url(url, timeout=12.0, max_bytes=1_800_000)
    if resp.status == 0 or resp.status >= 400:
        return {
            "url": url,
            "domain": normalize_domain(url),
            "status": resp.status,
            "error": resp.error or f"HTTP {resp.status}",
        }
    page = parse_html_page(resp.text, base_url=resp.final_url or url)
    text = page.visible_text
    text_ratio = round((len(text) / max(len(resp.text), 1)) * 100, 1)

    # Extract concrete fact signals: currency/prices, percentages, years/dates, question headings
    price_mentions = len(re.findall(r"(?:\$|€|£)\s?\d[\d,]*(?:\.\d+)?(?:\s*/\s*(?:mo|month|yr|year|seat|user))?", text, re.IGNORECASE))
    stat_mentions = len(re.findall(r"\b\d+(?:\.\d+)?%", text))
    question_headings = [h for h in (page.h2 + page.h3) if "?" in h or re.match(r"^(what|how|why|which|when|does|can|is|are)\b", h, re.IGNORECASE)]
    first_80_words = " ".join(text.split()[:80])

    return {
        "url": resp.final_url or url,
        "domain": normalize_domain(resp.final_url or url),
        "status": resp.status,
        "format": classify_content_format(resp.final_url or url, page.title),
        "title": page.title,
        "meta_description": page.meta_description,
        "h1": page.h1[:2],
        "h2_count": len(page.h2),
        "h3_count": len(page.h3),
        "h2_sample": page.h2[:12],
        "question_headings_count": len(question_headings),
        "word_count": page.word_count,
        "text_to_html_ratio": text_ratio,
        "tables_count": page.tables_count,
        "lists_count": page.lists_count,
        "price_mentions": price_mentions,
        "stat_mentions": stat_mentions,
        "has_freshness_date": len(page.published_dates) > 0,
        "freshness_dates": page.published_dates[:4],
        "json_ld_types": page.json_ld_types,
        "opening_excerpt": first_80_words,
    }


def compare_pages(own_url: str, winner_urls: List[str], allow_private: bool = False) -> Dict[str, Any]:
    own = _extract_page_profile(own_url, allow_private=allow_private)
    winners = [_extract_page_profile(u, allow_private=allow_private) for u in winner_urls[:4]]
    valid_winners = [w for w in winners if not w.get("error")]

    gaps: List[Dict[str, str]] = []
    if not own.get("error") and valid_winners:
        avg_words = round(sum(w["word_count"] for w in valid_winners) / len(valid_winners))
        max_tables = max(w["tables_count"] for w in valid_winners)
        any_dates = any(w["has_freshness_date"] for w in valid_winners)
        winner_schema = sorted({t for w in valid_winners for t in w.get("json_ld_types", [])})
        missing_schema = [t for t in winner_schema if t not in own.get("json_ld_types", [])]
        avg_q_heads = sum(w["question_headings_count"] for w in valid_winners) / len(valid_winners)
        avg_prices = sum(w["price_mentions"] for w in valid_winners) / len(valid_winners)

        if own["word_count"] < 250 or own["word_count"] < avg_words * 0.55:
            gaps.append({
                "signal": "SSR Content Depth",
                "gap": f"Your page renders {own['word_count']} words in raw HTML vs. {avg_words} avg across cited winners.",
                "fix": "Add concrete, factual sections answering buyer constraints directly in server-rendered HTML (not behind tabs or client-only modals).",
            })
        if max_tables > 0 and own["tables_count"] == 0:
            gaps.append({
                "signal": "Structured Comparison Table",
                "gap": f"Cited winners use HTML <table> elements (up to {max_tables}), while your page has 0.",
                "fix": "Add a clean, factual HTML <table> comparing plans, specs, or alternatives so AI extractors can lift rows verbatim.",
            })
        if avg_prices >= 2 and own["price_mentions"] == 0:
            gaps.append({
                "signal": "Concrete Pricing / Numeric Facts",
                "gap": f"Cited winners state explicit pricing/figures (~{round(avg_prices, 1)} mentions) while your page has none.",
                "fix": "State exact numbers, starting prices, limits, and concrete tradeoffs instead of vague marketing claims.",
            })
        if avg_q_heads >= 2 and own["question_headings_count"] == 0:
            gaps.append({
                "signal": "Question-Led H2/H3 Sections",
                "gap": "Cited winners organize key sections around exact buyer questions; your page has 0 question headings.",
                "fix": "Add H2/H3 headings phrased as real buyer questions, each followed immediately by a 40–60 word direct answer.",
            })
        if any_dates and not own["has_freshness_date"]:
            gaps.append({
                "signal": "Freshness Signal",
                "gap": "Cited winners expose machine-readable publish/updated dates (<time datetime> / article:modified_time).",
                "fix": "Include a visible 'Last updated' <time datetime='YYYY-MM-DD'> and matching dateModified in JSON-LD.",
            })
        if missing_schema:
            gaps.append({
                "signal": "Structured Data Parity",
                "gap": f"Cited winners include JSON-LD types missing on your page: {', '.join(missing_schema)}.",
                "fix": f"Add accurate JSON-LD matching visible content ({', '.join(missing_schema[:4])}).",
            })
        if own["text_to_html_ratio"] < 1.5 or (own["word_count"] < 400 and own["text_to_html_ratio"] < 4.0):
            gaps.append({
                "signal": "Low Text-to-HTML Ratio",
                "gap": f"Your page text-to-HTML ratio is {own['text_to_html_ratio']}% ({own['word_count']} words).",
                "fix": "Trim hydration script payloads and ensure core copy lives inside semantic <main>/<article> markup.",
            })

    return {
        "compared_at": now_iso(),
        "own_page": own,
        "cited_winners": winners,
        "structural_gaps": gaps,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare your page against top AI-cited winner URLs.")
    ap.add_argument("own_url", help="Your own page URL")
    ap.add_argument("winner_urls", nargs="+", help="1 to 4 competitor/third-party URLs that AI actually cites")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--allow-private", action="store_true", help="Allow private/localhost own_url")
    ap.add_argument("--json", action="store_true", help="Print JSON to stdout")
    args = ap.parse_args()

    result = compare_pages(args.own_url, args.winner_urls, allow_private=args.allow_private)
    ws = ensure_workspace(args.workspace)
    slug = re.sub(r"[^a-z0-9]+", "-", args.own_url.lower()).strip("-")[:50] or "page"
    out_path = ws / "data" / f"compare-{slug}.json"
    write_json(out_path, result)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        own = result["own_page"]
        print(f"Page Comparison: {own.get('url')}")
        print(f"  Own page: words={own.get('word_count')} | tables={own.get('tables_count')} | jsonld={own.get('json_ld_types')}")
        for w in result["cited_winners"]:
            if w.get("error"):
                print(f"  Winner: {w['url']} -> ERROR: {w['error']}")
            else:
                print(f"  Winner: {w['url']} | words={w['word_count']} | tables={w['tables_count']} | jsonld={w['json_ld_types']}")
        print("\nStructural Gaps to Close:")
        if not result["structural_gaps"]:
            print("  No major structural gaps detected — focus on factual clarity, unique proof points, and third-party corroboration.")
        for i, g in enumerate(result["structural_gaps"], 1):
            print(f"  {i}. {g['signal']}: {g['gap']}")
            print(f"     Fix: {g['fix']}")
        print(f"\nSaved -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
