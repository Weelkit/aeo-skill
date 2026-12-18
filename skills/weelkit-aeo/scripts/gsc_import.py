#!/usr/bin/env python3
"""Google Search Console & AI Referral Importer (Zero Extra Dependencies).

Works seamlessly with BOTH:
  1. Standard Google Search Console CSV exports (`Queries.csv` and/or `Pages.csv`
     downloaded straight from GSC Performance -> Export -> CSV)
  2. Normalized JSON pulled from a connected GSC MCP (`ahonn/mcp-server-gsc`) or
     official Google Analytics 4 MCP (`analytics-mcp`) for AI referral traffic

Cross-references organic Google rankings & impressions against `aeo/data/citations.json`
to surface the highest-ROI AEO gap: pages already ranking on Google (pos <= 10 with real
impressions) that AI engines are NOT yet citing.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from _aeo_common import (
    canonicalize_url,
    ensure_workspace,
    normalize_domain,
    now_iso,
    read_json,
    write_json,
)
from record_run import rebuild_aggregates

AI_REFERRER_ENGINES = {
    "chatgpt.com": "ChatGPT",
    "chat.openai.com": "ChatGPT",
    "perplexity.ai": "Perplexity",
    "claude.ai": "Claude",
    "gemini.google.com": "Gemini",
    "copilot.microsoft.com": "Bing Copilot",
    "grok.com": "Grok",
    "meta.ai": "Meta AI",
    "chat.deepseek.com": "DeepSeek",
    "kimi.moonshot.cn": "Kimi",
    "chat.qwen.ai": "Qwen",
}


def _to_float(val: Any) -> float:
    s = str(val or "").strip().replace(",", "").replace("%", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _to_int(val: Any) -> int:
    return int(round(_to_float(val)))


def parse_gsc_csv(path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse either a GSC Queries.csv or Pages.csv (auto-detects by first column header)."""
    queries: List[Dict[str, Any]] = []
    pages: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            return queries, pages
        headers = {h.lower().strip(): h for h in reader.fieldnames}
        key_col = (
            headers.get("top queries")
            or headers.get("query")
            or headers.get("top pages")
            or headers.get("page")
            or headers.get("url")
            or reader.fieldnames[0]
        )
        is_pages = "page" in key_col.lower() or "url" in key_col.lower()

        clicks_col = headers.get("clicks") or ""
        imp_col = headers.get("impressions") or ""
        ctr_col = headers.get("ctr") or ""
        pos_col = headers.get("position") or ""

        for row in reader:
            k = (row.get(key_col) or "").strip()
            if not k:
                continue
            item = {
                "clicks": _to_int(row.get(clicks_col)),
                "impressions": _to_int(row.get(imp_col)),
                "ctr_pct": round(_to_float(row.get(ctr_col)), 2),
                "position": round(_to_float(row.get(pos_col)), 2),
            }
            if is_pages or k.startswith(("http://", "https://")):
                pages.append({"url": canonicalize_url(k), **item})
            else:
                queries.append({"query": k, **item})
    return queries, pages


def import_gsc_data(
    workspace_dir: str | Path,
    *,
    csv_paths: List[Path] | None = None,
    json_path: Path | None = None,
) -> Dict[str, Any]:
    ws = ensure_workspace(workspace_dir)
    queries: List[Dict[str, Any]] = []
    pages: List[Dict[str, Any]] = []

    for cp in (csv_paths or []):
        if cp.is_file():
            q, p = parse_gsc_csv(cp)
            queries.extend(q)
            pages.extend(p)

    if json_path and json_path.is_file():
        data = read_json(json_path, {}) or {}
        for q in (data.get("queries") or []):
            if isinstance(q, dict) and q.get("query"):
                queries.append({
                    "query": str(q["query"]).strip(),
                    "clicks": _to_int(q.get("clicks")),
                    "impressions": _to_int(q.get("impressions")),
                    "ctr_pct": round(_to_float(q.get("ctr_pct", q.get("ctr"))), 2),
                    "position": round(_to_float(q.get("position")), 2),
                })
        for p in (data.get("pages") or []):
            if isinstance(p, dict) and (p.get("url") or p.get("page")):
                pages.append({
                    "url": canonicalize_url(str(p.get("url") or p.get("page"))),
                    "clicks": _to_int(p.get("clicks")),
                    "impressions": _to_int(p.get("impressions")),
                    "ctr_pct": round(_to_float(p.get("ctr_pct", p.get("ctr"))), 2),
                    "position": round(_to_float(p.get("position")), 2),
                })

    queries.sort(key=lambda x: (-x["impressions"], -x["clicks"]))
    pages.sort(key=lambda x: (-x["impressions"], -x["clicks"]))

    # Cross-reference with AI-cited own URLs in citations.json
    citations = read_json(ws / "data" / "citations.json", {}) or {}
    cited_own_urls: Set[str] = {
        canonicalize_url(u.get("url", ""))
        for u in (citations.get("urls") or [])
        if u.get("is_own_site")
    }

    google_winners_not_cited = [
        p for p in pages
        if p["impressions"] >= 50 and (p["position"] == 0 or p["position"] <= 12.0) and p["url"] not in cited_own_urls
    ][:25]

    out = {
        "imported_at": now_iso(),
        "queries_count": len(queries),
        "pages_count": len(pages),
        "top_queries": queries[:50],
        "top_pages": pages[:50],
        "google_winners_not_cited_by_ai": google_winners_not_cited,
    }
    write_json(ws / "data" / "gsc.json", out)
    return out


def import_ai_referrals(workspace_dir: str | Path, path: Path) -> Dict[str, Any]:
    """Import GA4 / analytics AI referral traffic from JSON or CSV into aeo/data/ai_referrals.json."""
    ws = ensure_workspace(workspace_dir)
    rows: List[Dict[str, Any]] = []
    if path.suffix.lower() == ".json":
        raw = read_json(path, [])
        items = raw if isinstance(raw, list) else (raw.get("rows") or raw.get("items") or [])
        for r in items:
            if not isinstance(r, dict):
                continue
            src = normalize_domain(str(r.get("source") or r.get("referrer") or ""))
            engine = r.get("engine") or AI_REFERRER_ENGINES.get(src) or src or "Unknown"
            rows.append({
                "engine": engine,
                "source": src,
                "landing_page": str(r.get("landing_page") or r.get("page") or "/"),
                "sessions": _to_int(r.get("sessions", r.get("visits"))),
                "conversions": _to_int(r.get("conversions")),
            })
    else:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                low = {k.lower().strip(): v for k, v in r.items()}
                src = normalize_domain(low.get("session source") or low.get("source") or low.get("referrer") or "")
                engine = AI_REFERRER_ENGINES.get(src)
                if not engine:
                    continue
                rows.append({
                    "engine": engine,
                    "source": src,
                    "landing_page": (low.get("landing page") or low.get("page") or "/").strip(),
                    "sessions": _to_int(low.get("sessions") or low.get("visits") or low.get("users")),
                    "conversions": _to_int(low.get("conversions") or low.get("key events")),
                })

    rows.sort(key=lambda x: (-x["sessions"], x["engine"]))
    by_engine: Dict[str, int] = {}
    for r in rows:
        by_engine[r["engine"]] = by_engine.get(r["engine"], 0) + r["sessions"]

    out = {
        "imported_at": now_iso(),
        "total_ai_sessions": sum(r["sessions"] for r in rows),
        "total_conversions": sum(r["conversions"] for r in rows),
        "by_engine": [{"engine": k, "sessions": v} for k, v in sorted(by_engine.items(), key=lambda x: -x[1])],
        "top_landing_pages": rows[:40],
    }
    write_json(ws / "data" / "ai_referrals.json", out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Import Google Search Console or GA4 AI referral data into aeo/data/.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--gsc-csv", action="append", default=[], help="Path to GSC Queries.csv and/or Pages.csv (repeatable)")
    ap.add_argument("--gsc-json", default="", help="Path to normalized GSC JSON (e.g. saved from a GSC MCP)")
    ap.add_argument("--ga4-file", default="", help="Path to GA4 / analytics CSV or JSON with AI referral traffic")
    args = ap.parse_args()

    if not args.gsc_csv and not args.gsc_json and not args.ga4_file:
        print("Provide --gsc-csv, --gsc-json, and/or --ga4-file.", file=sys.stderr)
        return 1

    if args.gsc_csv or args.gsc_json:
        res = import_gsc_data(
            args.workspace,
            csv_paths=[Path(p) for p in args.gsc_csv],
            json_path=Path(args.gsc_json) if args.gsc_json else None,
        )
        print(
            f"Imported GSC data: {res['queries_count']} queries, {res['pages_count']} pages | "
            f"{len(res['google_winners_not_cited_by_ai'])} high-impression Google winner(s) not yet cited by AI."
        )

    if args.ga4_file:
        ref = import_ai_referrals(args.workspace, Path(args.ga4_file))
        print(
            f"Imported AI referral traffic: {ref['total_ai_sessions']} sessions, "
            f"{ref['total_conversions']} conversions across {len(ref['by_engine'])} AI engine(s)."
        )

    rebuild_aggregates(args.workspace)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
