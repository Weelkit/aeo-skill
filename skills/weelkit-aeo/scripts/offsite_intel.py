#!/usr/bin/env python3
"""Off-Site Citation & Community Channel Intelligence (Zero API Keys).

Combines exact third-party cited URLs from `aeo/data/citations.json` and
discovered community discussions from `aeo/prompts.json` into concrete,
high-leverage off-site playbooks:
  - `aeo/offsite/targets.csv`         (ranked master spreadsheet)
  - `aeo/offsite/reddit-targets.md`   (exact Reddit threads + r/subreddits + mention gaps)
  - `aeo/offsite/directory-targets.md` (review directories, YouTube, LinkedIn, editorial listicles)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from _aeo_common import ensure_workspace, now_iso, read_json, write_json


def build_offsite_plan(workspace_dir: str | Path) -> Dict[str, Any]:
    ws = ensure_workspace(workspace_dir)
    citations = read_json(ws / "data" / "citations.json", {}) or {}
    prompts = read_json(ws / "prompts.json", {}) or {}
    profile = read_json(ws / "site-profile.json", {}) or {}
    brand = profile.get("brand") or prompts.get("brand") or "your brand"

    all_urls = [u for u in (citations.get("urls") or []) if not u.get("is_own_site")]

    reddit_cited = [u for u in all_urls if u.get("channel") == "reddit"]
    youtube_cited = [u for u in all_urls if u.get("channel") == "youtube"]
    linkedin_cited = [u for u in all_urls if u.get("channel") == "linkedin"]
    directory_cited = [u for u in all_urls if u.get("channel") == "review_directory"]
    editorial_cited = [
        u for u in all_urls
        if u.get("channel") in ("web", "community", "github")
        and u.get("format") in ("listicle_roundup", "comparison_page", "editorial_guide", "article_or_page", "community_or_video")
    ]

    # Also include active Reddit threads discovered during prompt_research.py even before live citation runs
    researched_reddit = ((prompts.get("evidence") or {}).get("reddit_threads")) or []
    cited_reddit_urls = {u["url"] for u in reddit_cited}
    extra_reddit = [t for t in researched_reddit if t.get("url") not in cited_reddit_urls]

    # Export master CSV
    csv_path = ws / "offsite" / "targets.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["priority", "channel", "subchannel", "brand_gap", "citations", "url", "title", "targeted_prompts"])
        for u in all_urls:
            prio = "P1" if u.get("brand_gap") == "brand_missing" and u.get("citations", 0) >= 2 else (
                "P2" if u.get("brand_gap") == "brand_missing" else "P3"
            )
            w.writerow([
                prio,
                u.get("channel", ""),
                u.get("subchannel", ""),
                u.get("brand_gap", ""),
                u.get("citations", 0),
                u.get("url", ""),
                u.get("title", ""),
                " || ".join((u.get("prompts") or [])[:4]),
            ])

    # Write Reddit Playbook
    reddit_md = [
        f"# Off-Site Reddit Citation Targets for {brand}",
        f"_Generated {now_iso()}_",
        "",
        "## Exact Reddit Threads Cited by AI Engines",
        "",
    ]
    if not reddit_cited:
        reddit_md.append("No Reddit URLs captured in `aeo/data/citations.json` yet. Run incognito browser captures first.")
    else:
        for i, u in enumerate(reddit_cited[:25], 1):
            gap = u.get("brand_gap", "brand_missing").replace("_", " ")
            prompts_str = "; ".join((u.get("prompts") or [])[:3])
            reddit_md.append(
                f"{i}. **{u.get('subchannel') or 'Reddit'}** — [{u.get('title') or u['url']}]({u['url']})\n"
                f"   - Citations: **{u['citations']}** | Engines: `{', '.join(u.get('engines') or [])}` | Status: `{gap}`\n"
                f"   - Prompts: {prompts_str or 'n/a'}"
            )
    if extra_reddit:
        reddit_md += ["", "## High-Intent Category Reddit Threads (From Live Demand Research)", ""]
        for t in extra_reddit[:12]:
            reddit_md.append(
                f"- **{t.get('subreddit', 'Reddit')}** ({t.get('score', 0)} pts, {t.get('num_comments', 0)} comments): [{t['title']}]({t['url']})"
            )
    reddit_md += [
        "",
        "## Non-Spam Participation Rules",
        "- Disclose your affiliation clearly if you work on the product; never astro-turf from fake accounts.",
        "- Answer the person's actual constraints first, including honest limitations and when a competitor fits better.",
        "- Link only when directly helpful, never drop naked promotional links.",
        "",
    ]
    (ws / "offsite" / "reddit-targets.md").write_text("\n".join(reddit_md), encoding="utf-8")

    # Write Directories, Video, LinkedIn & Editorial Listicles Playbook
    dir_md = [
        f"# Off-Site Directories, Video, LinkedIn & Editorial Targets for {brand}",
        f"_Generated {now_iso()}_",
        "",
        "## 1. Review Directories & Software Hubs Cited by AI",
        "",
    ]
    if directory_cited:
        for u in directory_cited[:20]:
            dir_md.append(f"- **{u['domain']}** ({u['citations']}x, `{u['brand_gap']}`): {u['url']}")
    else:
        dir_md.append("- No review directory citations recorded yet (common high-impact hubs: G2, Capterra, Software Advice, GetApp, AlternativeTo, TrustRadius, Product Hunt, Clutch, GitHub).")

    dir_md += ["", "## 2. YouTube Videos & Channels Cited by AI", ""]
    if youtube_cited:
        for u in youtube_cited[:15]:
            dir_md.append(f"- **{u['subchannel']}** ({u['citations']}x, `{u['brand_gap']}`): [{u.get('title') or u['url']}]({u['url']})")
    else:
        dir_md.append("- No YouTube citations recorded yet.")

    dir_md += ["", "## 3. LinkedIn Posts & Articles Cited by AI", ""]
    if linkedin_cited:
        for u in linkedin_cited[:15]:
            dir_md.append(f"- **{u['subchannel']}** ({u['citations']}x, `{u['brand_gap']}`): [{u.get('title') or u['url']}]({u['url']})")
    else:
        dir_md.append("- No LinkedIn citations recorded yet.")

    dir_md += ["", "## 4. Editorial Listicles & Comparison Articles Where You Are Missing", ""]
    missing_ed = [u for u in editorial_cited if u.get("brand_gap") == "brand_missing"]
    if missing_ed:
        for u in missing_ed[:25]:
            dir_md.append(
                f"- **{u['domain']}** (`{u['format']}`, {u['citations']}x): [{u.get('title') or u['url']}]({u['url']})"
            )
    else:
        dir_md.append("- No missing editorial roundup URLs recorded yet.")
    dir_md.append("")
    (ws / "offsite" / "directory-targets.md").write_text("\n".join(dir_md), encoding="utf-8")

    summary = {
        "generated_at": now_iso(),
        "total_third_party_urls": len(all_urls),
        "brand_missing_urls": sum(1 for u in all_urls if u.get("brand_gap") == "brand_missing"),
        "counts": {
            "reddit": len(reddit_cited),
            "youtube": len(youtube_cited),
            "linkedin": len(linkedin_cited),
            "review_directory": len(directory_cited),
            "editorial": len(editorial_cited),
        },
        "files": [
            str(csv_path),
            str(ws / "offsite" / "reddit-targets.md"),
            str(ws / "offsite" / "directory-targets.md"),
        ],
    }
    write_json(ws / "offsite" / "summary.json", summary)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Build ranked off-site citation & community action files.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--json", action="store_true", help="Print summary JSON")
    args = ap.parse_args()

    summary = build_offsite_plan(args.workspace)
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        c = summary["counts"]
        print(
            f"Off-Site Intelligence: {summary['total_third_party_urls']} third-party cited URLs "
            f"({summary['brand_missing_urls']} with brand missing) | "
            f"Reddit={c['reddit']} YouTube={c['youtube']} LinkedIn={c['linkedin']} Directories={c['review_directory']} Editorial={c['editorial']}"
        )
        for f in summary["files"]:
            print(f"  -> {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
