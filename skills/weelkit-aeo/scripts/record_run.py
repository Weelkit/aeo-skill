#!/usr/bin/env python3
"""Canonical AI Answer Recorder, Scorer & Workspace Aggregator.

Accepts answers from ANY source:
  1. Agent-native incognito browser captures (Mode 1)
  2. Local Playwright incognito captures (Mode 2, scripts/browser_capture.py)
  3. Manual copy-paste / markdown files or CLI flags

Writes normalized runs to `aeo/data/runs.jsonl` and deterministically rebuilds:
  - `aeo/data/visibility.json`   (unbranded discovery vs brand recall kept separate!)
  - `aeo/data/citations.json`    (deduplicated cited domains & exact URLs with channels)
  - `aeo/data/citations.csv`     (spreadsheet-ready exact URLs + r/subreddit + brand gap)
  - `aeo/data/hallucinations.json` (recorded factual inaccuracies & sources)
  - `aeo/data/gaps.json`         (ranked action queue across technical, on-site, off-site)
  - `aeo/snapshots/<date>.json`  (snapshot for longitudinal diffing)
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from _aeo_common import (
    append_jsonl,
    brand_mentioned_in_text,
    canonicalize_url,
    classify_citation_channel,
    classify_content_format,
    ensure_workspace,
    extract_urls_from_text,
    is_same_site,
    normalize_domain,
    now_iso,
    read_json,
    read_jsonl,
    today_str,
    write_json,
)


def _detect_recommendation_and_rank(
    answer_text: str,
    brand_name: str,
    aliases: List[str],
    competitors: List[str],
    not_confused_with: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[bool, Optional[int], List[str]]:
    """Estimate whether brand is explicitly recommended and its rank among mentioned entities."""
    mentioned_comps = [c for c in competitors if brand_mentioned_in_text(answer_text, c)]
    if not brand_mentioned_in_text(answer_text, brand_name, aliases, not_confused_with=not_confused_with):
        return (False, None, mentioned_comps)

    low = answer_text.lower()
    terms = [brand_name.lower()] + [a.lower() for a in aliases if a.strip()]
    first_pos = len(low)
    for t in terms:
        m = re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", low)
        if m and m.start() < first_pos:
            first_pos = m.start()

    # Rank relative to first appearance of mentioned competitors
    rank = 1
    for c in mentioned_comps:
        m = re.search(r"(?<!\w)" + re.escape(c.lower()) + r"(?!\w)", low)
        if m and m.start() < first_pos:
            rank += 1

    # Check positive recommendation cues near brand mention or numbered list leader
    window_start = max(0, first_pos - 140)
    window_end = min(len(low), first_pos + 220)
    snippet = low[window_start:window_end]
    positive_cues = (
        "recommend",
        "best for",
        "top pick",
        "standout",
        "strong choice",
        "ideal for",
        "leading",
        "great choice",
        "best overall",
        "well-suited",
        "worth considering",
    )
    negative_cues = (
        "not recommend",
        "avoid ",
        "instead of " + brand_name.lower(),
        "lacks ",
        "outdated",
        "discontinued",
    )
    is_recommended = (
        (rank <= 3 and any(cue in snippet for cue in positive_cues))
        or (rank == 1 and re.search(r"(?m)^\s*(?:1\.|\*\*1\.|-)\s", answer_text) is not None)
    ) and not any(nc in snippet for nc in negative_cues)

    return (is_recommended, rank, mentioned_comps)


def _detect_sentiment(answer_text: str, brand_name: str, aliases: List[str]) -> str:
    if not brand_mentioned_in_text(answer_text, brand_name, aliases):
        return "none"
    low = answer_text.lower()
    pos_words = len(re.findall(r"\b(best|strong|reliable|fast|clean|recommended|leading|great|excellent|popular|trusted|solid)\b", low))
    neg_words = len(re.findall(r"\b(expensive|buggy|slow|poor|avoid|limited|confusing|outdated|lacks|complaint|issue|downside)\b", low))
    if pos_words >= neg_words + 2:
        return "positive"
    if neg_words >= pos_words + 2:
        return "negative"
    return "neutral"


def build_run_record(
    *,
    prompt: str,
    engine: str,
    answer_text: str,
    brand: str,
    domain: str,
    prompt_id: str = "",
    bucket: str = "unbranded_discovery",
    status: str = "answered",
    aliases: Optional[List[str]] = None,
    competitors: Optional[List[str]] = None,
    not_confused_with: Optional[List[Dict[str, Any]]] = None,
    cited_urls: Optional[List[Any]] = None,
    retrieved_urls: Optional[List[Any]] = None,
    fanout_queries: Optional[List[str]] = None,
    factual_issues: Optional[List[str]] = None,
    capture_mode: str = "agent_browser",
    incognito: bool = True,
    captured_at: str = "",
) -> Dict[str, Any]:
    alias_list = [a.strip() for a in (aliases or []) if a.strip()]
    comp_list = [c.strip() for c in (competitors or []) if c.strip()]
    dom = normalize_domain(domain)
    run_status = status if status in ("answered", "no_answer", "failed") else "answered"
    if run_status == "answered" and not (answer_text or "").strip():
        run_status = "no_answer"

    # Normalize cited URLs (accept either strings or {url, title} dicts) + auto-extract any URLs inside answer text
    norm_citations: List[Dict[str, str]] = []
    seen_cite: Set[str] = set()

    def _add_cite(raw_u: str, title: str = "") -> None:
        c = canonicalize_url(raw_u)
        if not c or c in seen_cite:
            return
        seen_cite.add(c)
        ch, sub = classify_citation_channel(c)
        norm_citations.append({
            "url": c,
            "domain": normalize_domain(c),
            "title": (title or "").strip(),
            "channel": ch,
            "subchannel": sub,
            "format": classify_content_format(c, title),
            "is_own_site": is_same_site(c, dom),
        })

    for item in (cited_urls or []):
        if isinstance(item, dict) and item.get("url"):
            _add_cite(str(item["url"]), str(item.get("title") or ""))
        elif isinstance(item, str) and item.strip():
            _add_cite(item.strip())

    for u in extract_urls_from_text(answer_text):
        _add_cite(u)

    norm_retrieved: List[Dict[str, str]] = []
    seen_ret: Set[str] = set()
    for item in (retrieved_urls or []):
        raw_u = str(item.get("url") if isinstance(item, dict) else item or "").strip()
        title = str(item.get("title") or "") if isinstance(item, dict) else ""
        c = canonicalize_url(raw_u)
        if not c or c in seen_ret:
            continue
        seen_ret.add(c)
        norm_retrieved.append({
            "url": c,
            "domain": normalize_domain(c),
            "title": title.strip(),
            "is_own_site": is_same_site(c, dom),
            "cited": c in seen_cite,
        })

    mentioned = brand_mentioned_in_text(answer_text, brand, alias_list, dom, not_confused_with=not_confused_with)
    cited_own = any(c["is_own_site"] for c in norm_citations)
    if cited_own:
        mentioned = True
    recommended, rank, mentioned_comps = _detect_recommendation_and_rank(
        answer_text, brand, alias_list, comp_list, not_confused_with=not_confused_with
    )
    sentiment = _detect_sentiment(answer_text, brand, alias_list) if mentioned else "none"

    return {
        "captured_at": captured_at or now_iso(),
        "date": (captured_at or now_iso())[:10],
        "prompt_id": prompt_id or "",
        "prompt": prompt.strip(),
        "bucket": bucket or "unbranded_discovery",
        "status": run_status,
        "engine": engine.strip().lower(),
        "capture_mode": capture_mode,
        "incognito": bool(incognito),
        "brand_mentioned": mentioned,
        "brand_cited": cited_own,
        "brand_recommended": recommended,
        "brand_rank": rank,
        "sentiment": sentiment,
        "competitors_mentioned": mentioned_comps,
        "cited_urls": norm_citations,
        "retrieved_urls": norm_retrieved,
        "fanout_queries": [q.strip() for q in (fanout_queries or []) if str(q).strip()],
        "factual_issues": [f.strip() for f in (factual_issues or []) if str(f).strip()],
        "answer_excerpt": re.sub(r"\s+", " ", answer_text).strip()[:600],
        "answer_word_count": len(re.findall(r"\b\w+\b", answer_text or "")),
    }


def rebuild_aggregates(workspace_dir: str | Path) -> Dict[str, Any]:
    """Recompute visibility.json, citations.json, citations.csv, hallucinations.json, gaps.json, and today's snapshot."""
    ws = ensure_workspace(workspace_dir)
    profile = read_json(ws / "site-profile.json", {}) or {}
    readiness = read_json(ws / "readiness.json", {}) or {}
    site_graph = read_json(ws / "site-graph.json", {}) or {}
    retrieval = read_json(ws / "data" / "retrieval.json", {}) or {}
    gsc = read_json(ws / "data" / "gsc.json", {}) or {}
    runs = read_jsonl(ws / "data" / "runs.jsonl")

    brand = profile.get("brand", "")
    own_domain = normalize_domain(profile.get("domain") or readiness.get("domain") or "")
    competitors = profile.get("competitors") or []

    def _calc_rates(subset: List[Dict[str, Any]]) -> Dict[str, Any]:
        answered = [r for r in subset if (r.get("status") or "answered") == "answered"]
        no_ans = len(subset) - len(answered)
        n = len(answered)
        if n == 0:
            return {
                "runs": 0,
                "no_answer_runs": no_ans,
                "mention_rate_pct": 0.0,
                "citation_rate_pct": 0.0,
                "recommendation_rate_pct": 0.0,
                "avg_rank": None,
            }
        m = sum(1 for r in answered if r.get("brand_mentioned"))
        c = sum(1 for r in answered if r.get("brand_cited"))
        rec = sum(1 for r in answered if r.get("brand_recommended"))
        ranks = [r["brand_rank"] for r in answered if isinstance(r.get("brand_rank"), int)]
        return {
            "runs": n,
            "no_answer_runs": no_ans,
            "mention_rate_pct": round((m / n) * 100, 1),
            "citation_rate_pct": round((c / n) * 100, 1),
            "recommendation_rate_pct": round((rec / n) * 100, 1),
            "avg_rank": round(sum(ranks) / len(ranks), 2) if ranks else None,
        }

    unbranded = [r for r in runs if r.get("bucket") != "brand_recall"]
    brand_recall = [r for r in runs if r.get("bucket") == "brand_recall"]

    by_engine: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    by_prompt: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    comp_counts: collections.Counter[str] = collections.Counter()
    hallucinations: List[Dict[str, Any]] = []

    # Aggregate exact cited URLs & domains
    url_agg: Dict[str, Dict[str, Any]] = {}
    domain_agg: Dict[str, Dict[str, Any]] = {}
    channel_counts: collections.Counter[str] = collections.Counter()
    format_counts: collections.Counter[str] = collections.Counter()
    fanout_counts: collections.Counter[str] = collections.Counter()
    dropped_own_pages: Dict[str, Dict[str, Any]] = {}

    for r in runs:
        eng = r.get("engine") or "unknown"
        by_engine[eng].append(r)
        by_prompt[r.get("prompt") or ""].append(r)
        for comp in r.get("competitors_mentioned") or []:
            comp_counts[comp] += 1
        for issue in r.get("factual_issues") or []:
            hallucinations.append({
                "date": r.get("date"),
                "engine": eng,
                "prompt": r.get("prompt"),
                "issue": issue,
                "cited_urls": [u.get("url") for u in (r.get("cited_urls") or [])[:5]],
            })
        for fq in r.get("fanout_queries") or []:
            fanout_counts[fq] += 1

        cited_in_run = r.get("cited_urls") or []
        for c in cited_in_run:
            u = c.get("url") or ""
            dom = c.get("domain") or normalize_domain(u)
            ch = c.get("channel") or "web"
            sub = c.get("subchannel") or ""
            fmt = c.get("format") or "article_or_page"
            own_flag = bool(c.get("is_own_site")) or is_same_site(u, own_domain)
            if not u:
                continue
            channel_counts[ch] += 1
            format_counts[fmt] += 1

            entry = url_agg.setdefault(u, {
                "url": u,
                "domain": dom,
                "title": c.get("title") or "",
                "channel": ch,
                "subchannel": sub,
                "format": fmt,
                "is_own_site": own_flag,
                "citations": 0,
                "engines": set(),
                "prompts": set(),
                "brand_mentioned_in_answers": 0,
                "brand_cited_in_answers": 0,
            })
            entry["citations"] += 1
            if not entry["title"] and c.get("title"):
                entry["title"] = c["title"]
            entry["engines"].add(eng)
            if r.get("prompt"):
                entry["prompts"].add(r["prompt"])
            if r.get("brand_mentioned"):
                entry["brand_mentioned_in_answers"] += 1
            if r.get("brand_cited"):
                entry["brand_cited_in_answers"] += 1

            dentry = domain_agg.setdefault(dom, {
                "domain": dom,
                "channel": ch,
                "is_own_site": own_flag,
                "citations": 0,
                "unique_urls": set(),
                "engines": set(),
                "prompts": set(),
            })
            dentry["citations"] += 1
            dentry["unique_urls"].add(u)
            dentry["engines"].add(eng)
            if r.get("prompt"):
                dentry["prompts"].add(r["prompt"])

        # Track retrieved-but-dropped own pages inside runs
        for ret in r.get("retrieved_urls") or []:
            if (ret.get("is_own_site") or is_same_site(ret.get("url", ""), own_domain)) and not ret.get("cited"):
                ru = ret.get("url")
                dp = dropped_own_pages.setdefault(ru, {
                    "url": ru,
                    "title": ret.get("title") or "",
                    "drop_count": 0,
                    "prompts": set(),
                    "beaten_by": [],
                })
                dp["drop_count"] += 1
                if r.get("prompt"):
                    dp["prompts"].add(r["prompt"])
                for winner in cited_in_run[:3]:
                    if not winner.get("is_own_site") and winner.get("url") not in dp["beaten_by"]:
                        dp["beaten_by"].append(winner["url"])

    # Finalize serializable lists
    cited_urls_list = []
    for entry in url_agg.values():
        gap_status = "own_site"
        if not entry["is_own_site"]:
            if entry["brand_cited_in_answers"] > 0:
                gap_status = "brand_cited_alongside"
            elif entry["brand_mentioned_in_answers"] > 0:
                gap_status = "brand_mentioned_only"
            else:
                gap_status = "brand_missing"
        cited_urls_list.append({
            "url": entry["url"],
            "domain": entry["domain"],
            "title": entry["title"],
            "channel": entry["channel"],
            "subchannel": entry["subchannel"],
            "format": entry["format"],
            "is_own_site": entry["is_own_site"],
            "citations": entry["citations"],
            "engines": sorted(entry["engines"]),
            "prompts": sorted(entry["prompts"]),
            "brand_gap": gap_status,
        })
    cited_urls_list.sort(key=lambda x: (-x["citations"], x["domain"], x["url"]))

    cited_domains_list = []
    for dentry in domain_agg.values():
        cited_domains_list.append({
            "domain": dentry["domain"],
            "channel": dentry["channel"],
            "is_own_site": dentry["is_own_site"],
            "citations": dentry["citations"],
            "unique_url_count": len(dentry["unique_urls"]),
            "engines": sorted(dentry["engines"]),
            "prompt_count": len(dentry["prompts"]),
        })
    cited_domains_list.sort(key=lambda x: (-x["citations"], x["domain"]))

    dropped_list = []
    for dp in dropped_own_pages.values():
        dropped_list.append({
            "url": dp["url"],
            "title": dp["title"],
            "drop_count": dp["drop_count"],
            "prompts": sorted(dp["prompts"]),
            "beaten_by": dp["beaten_by"][:5],
        })
    dropped_list.sort(key=lambda x: -x["drop_count"])

    # Competitor Share of Voice on unbranded prompts
    sov = []
    unb_count = max(len(unbranded), 1)
    if brand:
        own_unb_mentions = sum(1 for r in unbranded if r.get("brand_mentioned"))
        sov.append({
            "name": brand,
            "is_own_brand": True,
            "mentions": own_unb_mentions,
            "mention_rate_pct": round((own_unb_mentions / unb_count) * 100, 1) if unbranded else 0.0,
        })
    comp_unb: collections.Counter[str] = collections.Counter()
    for r in unbranded:
        for c in r.get("competitors_mentioned") or []:
            comp_unb[c] += 1
    for cname in list(dict.fromkeys(list(competitors) + list(comp_unb.keys()))):
        cnt = comp_unb.get(cname, 0)
        sov.append({
            "name": cname,
            "is_own_brand": False,
            "mentions": cnt,
            "mention_rate_pct": round((cnt / unb_count) * 100, 1) if unbranded else 0.0,
        })
    sov.sort(key=lambda x: (-x["mentions"], x["name"].lower()))

    visibility = {
        "updated_at": now_iso(),
        "brand": brand,
        "domain": own_domain,
        "total_runs": len(runs),
        "overall": _calc_rates(runs),
        "unbranded_discovery": _calc_rates(unbranded),
        "brand_recall": _calc_rates(brand_recall),
        "by_engine": {eng: _calc_rates(rs) for eng, rs in sorted(by_engine.items())},
        "share_of_voice_unbranded": sov,
        "top_fanout_queries": [{"query": q, "count": c} for q, c in fanout_counts.most_common(25)],
        "dropped_own_pages": dropped_list,
        "prompts_summary": [
            {
                "prompt": p,
                "runs": len(rs),
                "bucket": rs[-1].get("bucket", "unbranded_discovery"),
                "mention_rate_pct": _calc_rates(rs)["mention_rate_pct"],
                "citation_rate_pct": _calc_rates(rs)["citation_rate_pct"],
                "engines": sorted({r.get("engine", "") for r in rs}),
            }
            for p, rs in sorted(by_prompt.items())
        ],
    }

    citations_doc = {
        "updated_at": now_iso(),
        "total_citations": sum(x["citations"] for x in cited_urls_list),
        "unique_urls": len(cited_urls_list),
        "unique_domains": len(cited_domains_list),
        "channel_counts": dict(channel_counts),
        "winning_formats": [{"format": f, "citations": c} for f, c in format_counts.most_common()],
        "domains": cited_domains_list,
        "urls": cited_urls_list,
    }

    # Build unified prioritized action queue (gaps.json)
    gaps: List[Dict[str, Any]] = []
    for fx in readiness.get("top_fixes") or []:
        gaps.append({
            "priority": "P0" if fx.get("impact") == "high" else "P1",
            "category": "technical_readiness",
            "title": fx.get("title"),
            "detail": fx.get("detail"),
            "action": fx.get("action"),
        })
    sg_sum = site_graph.get("summary") or {}
    if sg_sum.get("broken_pages", 0) > 0:
        gaps.append({
            "priority": "P0",
            "category": "site_graph",
            "title": f"Fix {sg_sum['broken_pages']} broken internal page(s)",
            "detail": "Crawled internal pages returned 4xx/5xx or failed.",
            "action": "Inspect aeo/site-graph.json -> issues.broken_pages and repair links or add 301 redirects.",
        })
    if sg_sum.get("thin_or_csr_pages", 0) > 0:
        gaps.append({
            "priority": "P1",
            "category": "site_graph",
            "title": f"Render {sg_sum['thin_or_csr_pages']} thin or JS-only page(s) server-side",
            "detail": "Pages have fewer than 120 words in raw HTML.",
            "action": "Inspect aeo/site-graph.json -> issues.thin_or_csr_pages and enable SSR/SSG.",
        })
    for h in hallucinations[:5]:
        gaps.append({
            "priority": "P0",
            "category": "factual_accuracy",
            "title": f"Correct AI factual error on {h['engine']}",
            "detail": h["issue"],
            "action": "Publish explicit, unambiguous pricing/product facts in raw HTML + /llms.txt + update stale third-party listings cited alongside.",
        })
    merged_dropped = dropped_list + (retrieval.get("dropped_own_pages") or [])
    seen_drop: Set[str] = set()
    for dp in merged_dropped:
        du = dp.get("url")
        if not du or du in seen_drop:
            continue
        seen_drop.add(du)
        beaten = dp.get("beaten_by") or dp.get("beaten_by_urls") or []
        gaps.append({
            "priority": "P1",
            "category": "retrieved_but_dropped",
            "title": f"Upgrade retrieved-but-dropped page: {du}",
            "detail": f"AI retrieved this page ({dp.get('drop_count', 1)}x) but cited competitors instead.",
            "action": f"Run scripts/page_compare.py {du} {' '.join(beaten[:2])} to close structural, table, and direct-answer gaps.",
        })
    for gp in (gsc.get("google_winners_not_cited_by_ai") or [])[:5]:
        gaps.append({
            "priority": "P1",
            "category": "gsc_ai_gap",
            "title": f"High-impression Google page not yet cited by AI: {gp.get('url')}",
            "detail": f"{gp.get('impressions', 0)} impressions, avg pos {gp.get('position', '?')} in Google Search Console, 0 AI citations.",
            "action": "Add a concise direct-answer lead, structured HTML comparison/pricing table, and JSON-LD so AI engines extract it as reliably as Google ranks it.",
        })
    missing_offsite = [u for u in cited_urls_list if not u["is_own_site"] and u["brand_gap"] == "brand_missing"]
    for u in missing_offsite[:6]:
        gaps.append({
            "priority": "P2",
            "category": f"offsite_{u['channel']}",
            "title": f"Missing from cited {u['subchannel'] or u['domain']} URL ({u['citations']}x)",
            "detail": u["url"],
            "action": "Add a genuine, non-spammy contribution, listing update, or pitch on this exact thread/directory/article.",
        })

    write_json(ws / "data" / "visibility.json", visibility)
    write_json(ws / "data" / "citations.json", citations_doc)
    write_json(ws / "data" / "hallucinations.json", {"updated_at": now_iso(), "count": len(hallucinations), "items": hallucinations})
    write_json(ws / "data" / "gaps.json", {"updated_at": now_iso(), "count": len(gaps), "items": gaps})

    # Write spreadsheet-ready citations.csv
    csv_path = ws / "data" / "citations.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["url", "domain", "channel", "subchannel", "format", "citations", "brand_gap", "engines", "prompts", "title"])
        for u in cited_urls_list:
            w.writerow([
                u["url"],
                u["domain"],
                u["channel"],
                u["subchannel"],
                u["format"],
                u["citations"],
                u["brand_gap"],
                "|".join(u["engines"]),
                " || ".join(u["prompts"][:5]),
                u["title"],
            ])

    # Write daily snapshot for diffing over time
    snap_date = today_str()
    snapshot = {
        "date": snap_date,
        "generated_at": now_iso(),
        "domain": own_domain,
        "brand": brand,
        "readiness_score": readiness.get("score"),
        "readiness_stage": readiness.get("stage"),
        "readiness_stage_name": readiness.get("stage_name"),
        "total_runs": visibility["total_runs"],
        "unbranded_discovery": visibility["unbranded_discovery"],
        "brand_recall": visibility["brand_recall"],
        "hallucination_count": len(hallucinations),
        "own_cited_urls": [u["url"] for u in cited_urls_list if u["is_own_site"]],
        "top_cited_domains": [{"domain": d["domain"], "citations": d["citations"]} for d in cited_domains_list[:15]],
        "open_gaps_count": len(gaps),
    }
    write_json(ws / "snapshots" / f"{snap_date}.json", snapshot)
    return visibility


def main() -> int:
    ap = argparse.ArgumentParser(description="Record a captured AI search run and rebuild aeo/data/ aggregates.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--rebuild-only", action="store_true", help="Recompute aggregates from existing runs.jsonl without adding a new run")
    ap.add_argument("--from-json", default="", help="Path to a JSON file containing one run dict or a list of run dicts to ingest")
    ap.add_argument("--prompt", default="", help="Prompt text")
    ap.add_argument("--prompt-id", default="", help="Optional prompt ID (e.g., p01)")
    ap.add_argument("--bucket", default="unbranded_discovery", help="unbranded_discovery | comparison | pricing_fit | brand_recall")
    ap.add_argument("--status", default="answered", help="answered | no_answer | failed (non-answered runs excluded from mention denominator)")
    ap.add_argument("--engine", default="", help="AI engine name (chatgpt, perplexity, google_ai, bing_copilot, gemini, claude)")
    ap.add_argument("--answer-file", default="", help="Path to file containing captured answer text/markdown")
    ap.add_argument("--answer-text", default="", help="Inline captured answer text")
    ap.add_argument("--brand", default="", help="Brand name (falls back to aeo/site-profile.json)")
    ap.add_argument("--domain", default="", help="Brand domain (falls back to aeo/site-profile.json)")
    ap.add_argument("--competitors", default="", help="Comma-separated competitors (falls back to site-profile.json)")
    ap.add_argument("--cite", action="append", default=[], help="Cited URL (repeatable)")
    ap.add_argument("--retrieved", action="append", default=[], help="Retrieved URL (repeatable)")
    ap.add_argument("--fanout", action="append", default=[], help="Observed search fan-out query (repeatable)")
    ap.add_argument("--factual-issue", action="append", default=[], help="Recorded factual inaccuracy (repeatable)")
    ap.add_argument("--capture-mode", default="agent_browser", help="agent_browser | playwright_incognito | manual_paste")
    args = ap.parse_args()

    ws = ensure_workspace(args.workspace)
    profile = read_json(ws / "site-profile.json", {}) or {}
    brand = args.brand or profile.get("brand", "")
    domain = args.domain or profile.get("domain", "")
    aliases = profile.get("aliases") or []
    not_confused = profile.get("not_confused_with") or []
    competitors = (
        [c.strip() for c in args.competitors.split(",") if c.strip()]
        if args.competitors
        else (profile.get("competitors") or [])
    )

    runs_path = ws / "data" / "runs.jsonl"

    if not args.rebuild_only:
        if args.from_json:
            payload = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
            items = payload if isinstance(payload, list) else [payload]
            for it in items:
                rec = build_run_record(
                    prompt=it.get("prompt", ""),
                    prompt_id=it.get("prompt_id", ""),
                    bucket=it.get("bucket", "unbranded_discovery"),
                    status=it.get("status", "answered"),
                    engine=it.get("engine", "unknown"),
                    answer_text=it.get("answer_text", ""),
                    brand=it.get("brand") or brand,
                    domain=it.get("domain") or domain,
                    aliases=it.get("aliases") or aliases,
                    competitors=it.get("competitors") or competitors,
                    not_confused_with=it.get("not_confused_with") or not_confused,
                    cited_urls=it.get("cited_urls") or [],
                    retrieved_urls=it.get("retrieved_urls") or [],
                    fanout_queries=it.get("fanout_queries") or [],
                    factual_issues=it.get("factual_issues") or [],
                    capture_mode=it.get("capture_mode", args.capture_mode),
                    incognito=it.get("incognito", True),
                    captured_at=it.get("captured_at", ""),
                )
                append_jsonl(runs_path, rec)
        else:
            if not args.prompt or not args.engine:
                print("ERROR: --prompt and --engine are required unless --rebuild-only or --from-json is passed.", file=sys.stderr)
                return 1
            ans_text = args.answer_text
            if args.answer_file:
                ans_text = Path(args.answer_file).read_text(encoding="utf-8")
            rec = build_run_record(
                prompt=args.prompt,
                prompt_id=args.prompt_id,
                bucket=args.bucket,
                status=args.status,
                engine=args.engine,
                answer_text=ans_text,
                brand=brand,
                domain=domain,
                aliases=aliases,
                competitors=competitors,
                not_confused_with=not_confused,
                cited_urls=args.cite,
                retrieved_urls=args.retrieved,
                fanout_queries=args.fanout,
                factual_issues=args.factual_issue,
                capture_mode=args.capture_mode,
            )
            append_jsonl(runs_path, rec)

    vis = rebuild_aggregates(ws)
    unb = vis["unbranded_discovery"]
    br = vis["brand_recall"]
    print(
        f"Updated workspace '{ws}': {vis['total_runs']} total run(s) | "
        f"Unbranded ({unb['runs']}): mention={unb['mention_rate_pct']}% cite={unb['citation_rate_pct']}% rec={unb['recommendation_rate_pct']}% | "
        f"Brand recall ({br['runs']}): mention={br['mention_rate_pct']}% cite={br['citation_rate_pct']}%"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
