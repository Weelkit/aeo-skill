#!/usr/bin/env python3
"""Longitudinal AEO Snapshot Diff Tool.

Compares two point-in-time snapshots inside `aeo/snapshots/` (default: previous
snapshot vs. latest snapshot) to measure concrete movement after shipping fixes:
  - AI Readiness score & stage delta
  - Unbranded discovery Mention / Citation / Recommendation deltas
  - Brand recall & hallucination count delta
  - Newly cited vs. lost own-site URLs
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from _aeo_common import read_json


def _delta(new: Any, old: Any) -> Any:
    if isinstance(new, (int, float)) and isinstance(old, (int, float)):
        return round(new - old, 1)
    return None


def diff_snapshots(base: Dict[str, Any], latest: Dict[str, Any]) -> Dict[str, Any]:
    b_unb = base.get("unbranded_discovery") or {}
    l_unb = latest.get("unbranded_discovery") or {}
    b_own = set(base.get("own_cited_urls") or [])
    l_own = set(latest.get("own_cited_urls") or [])

    return {
        "baseline_date": base.get("date"),
        "latest_date": latest.get("date"),
        "readiness_score": {
            "baseline": base.get("readiness_score"),
            "latest": latest.get("readiness_score"),
            "delta": _delta(latest.get("readiness_score"), base.get("readiness_score")),
        },
        "unbranded_mention_rate_pct": {
            "baseline": b_unb.get("mention_rate_pct", 0.0),
            "latest": l_unb.get("mention_rate_pct", 0.0),
            "delta": _delta(l_unb.get("mention_rate_pct", 0.0), b_unb.get("mention_rate_pct", 0.0)),
        },
        "unbranded_citation_rate_pct": {
            "baseline": b_unb.get("citation_rate_pct", 0.0),
            "latest": l_unb.get("citation_rate_pct", 0.0),
            "delta": _delta(l_unb.get("citation_rate_pct", 0.0), b_unb.get("citation_rate_pct", 0.0)),
        },
        "unbranded_recommendation_rate_pct": {
            "baseline": b_unb.get("recommendation_rate_pct", 0.0),
            "latest": l_unb.get("recommendation_rate_pct", 0.0),
            "delta": _delta(l_unb.get("recommendation_rate_pct", 0.0), b_unb.get("recommendation_rate_pct", 0.0)),
        },
        "hallucinations": {
            "baseline": base.get("hallucination_count", 0),
            "latest": latest.get("hallucination_count", 0),
            "delta": _delta(latest.get("hallucination_count", 0), base.get("hallucination_count", 0)),
        },
        "newly_cited_own_urls": sorted(l_own - b_own),
        "lost_cited_own_urls": sorted(b_own - l_own),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Diff two AEO snapshots to measure proof of lift.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--baseline", default="", help="Optional baseline snapshot JSON path")
    ap.add_argument("--latest", default="", help="Optional latest snapshot JSON path")
    ap.add_argument("--json", action="store_true", help="Print JSON diff")
    args = ap.parse_args()

    snap_dir = Path(args.workspace) / "snapshots"
    if args.baseline and args.latest:
        base_p, latest_p = Path(args.baseline), Path(args.latest)
    else:
        snaps = sorted(snap_dir.glob("*.json"))
        if len(snaps) < 2:
            print(f"Need at least 2 snapshots in {snap_dir} to diff (found {len(snaps)}).", file=sys.stderr)
            return 1
        base_p, latest_p = snaps[-2], snaps[-1]

    base = read_json(base_p)
    latest = read_json(latest_p)
    if not base or not latest:
        print("ERROR: Could not read snapshot JSON files.", file=sys.stderr)
        return 1

    d = diff_snapshots(base, latest)
    if args.json:
        print(json.dumps(d, indent=2))
    else:
        def _fmt(v: Any) -> str:
            if v is None:
                return "n/a"
            return f"+{v}" if v > 0 else str(v)

        print(f"AEO Progress Diff: {d['baseline_date']} -> {d['latest_date']}")
        print(f"  Readiness Score:       {d['readiness_score']['baseline']} -> {d['readiness_score']['latest']} ({_fmt(d['readiness_score']['delta'])})")
        print(f"  Unbranded Mention:     {d['unbranded_mention_rate_pct']['baseline']}% -> {d['unbranded_mention_rate_pct']['latest']}% ({_fmt(d['unbranded_mention_rate_pct']['delta'])}%)")
        print(f"  Unbranded Citation:    {d['unbranded_citation_rate_pct']['baseline']}% -> {d['unbranded_citation_rate_pct']['latest']}% ({_fmt(d['unbranded_citation_rate_pct']['delta'])}%)")
        print(f"  Unbranded Recommend:   {d['unbranded_recommendation_rate_pct']['baseline']}% -> {d['unbranded_recommendation_rate_pct']['latest']}% ({_fmt(d['unbranded_recommendation_rate_pct']['delta'])}%)")
        print(f"  Hallucinations:        {d['hallucinations']['baseline']} -> {d['hallucinations']['latest']} ({_fmt(d['hallucinations']['delta'])})")
        if d["newly_cited_own_urls"]:
            print("  Newly Cited Own URLs:", ", ".join(d["newly_cited_own_urls"]))
        if d["lost_cited_own_urls"]:
            print("  Lost Cited Own URLs: ", ", ".join(d["lost_cited_own_urls"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
