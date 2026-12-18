#!/usr/bin/env python3
"""Self-Contained Local Interactive AEO HTML Dashboard Builder.

Reads `aeo/readiness.json`, `aeo/site-graph.json`, `aeo/data/visibility.json`,
`aeo/data/citations.json`, `aeo/data/retrieval.json`, `aeo/data/hallucinations.json`,
and `aeo/data/gaps.json`, and compiles them into one standalone HTML file:
`aeo/report.html` (zero server, zero external CDN dependencies — open directly
in any browser).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from _aeo_common import ensure_workspace, escape_html, now_iso, read_json


def _badge(text: str, tone: str = "neutral") -> str:
    return f'<span class="badge badge-{tone}">{escape_html(text)}</span>'


def build_html_report(workspace_dir: str | Path) -> Path:
    ws = ensure_workspace(workspace_dir)
    profile = read_json(ws / "site-profile.json", {}) or {}
    readiness = read_json(ws / "readiness.json", {}) or {}
    site_graph = read_json(ws / "site-graph.json", {}) or {}
    visibility = read_json(ws / "data" / "visibility.json", {}) or {}
    citations = read_json(ws / "data" / "citations.json", {}) or {}
    retrieval = read_json(ws / "data" / "retrieval.json", {}) or {}
    hallucinations = read_json(ws / "data" / "hallucinations.json", {}) or {}
    gaps = read_json(ws / "data" / "gaps.json", {}) or {}
    gsc = read_json(ws / "data" / "gsc.json", {}) or {}
    backlinks = read_json(ws / "data" / "backlinks.json", {}) or {}
    ai_referrals = read_json(ws / "data" / "ai_referrals.json", {}) or {}
    dir_targets = read_json(ws / "data" / "directory_targets.json", {}) or {}

    brand = profile.get("brand") or visibility.get("brand") or readiness.get("domain") or "Website"
    domain = profile.get("domain") or readiness.get("domain") or visibility.get("domain") or ""
    score = readiness.get("score")
    stage_name = readiness.get("stage_name") or "Not audited"
    unb = visibility.get("unbranded_discovery") or {}
    br = visibility.get("brand_recall") or {}

    # Bot probes rows
    bot_rows = []
    for p in readiness.get("agent_probes") or []:
        ok = p.get("reachable") and p.get("robots_allowed")
        status_b = _badge("Reachable", "ok") if ok else _badge("Blocked", "fail")
        robots_b = _badge("Allow", "ok") if p.get("robots_allowed") else _badge("Disallow", "fail")
        bot_rows.append(
            f"<tr><td><strong>{escape_html(p.get('agent'))}</strong><div class='sub'>{escape_html(p.get('operator'))}</div></td>"
            f"<td>{escape_html(p.get('purpose'))}</td>"
            f"<td>{robots_b}</td>"
            f"<td><code>{escape_html(p.get('http_status'))}</code></td>"
            f"<td>{status_b}</td></tr>"
        )
    bot_table_html = "".join(bot_rows) or "<tr><td colspan='5' class='muted'>Run scripts/readiness_check.py to populate live AI bot probes.</td></tr>"

    # Share of Voice bars
    sov_rows = []
    for item in (visibility.get("share_of_voice_unbranded") or [])[:10]:
        pct = float(item.get("mention_rate_pct") or 0)
        cls = "bar-fill bar-own" if item.get("is_own_brand") else "bar-fill"
        tag = " <span class='badge badge-info'>You</span>" if item.get("is_own_brand") else ""
        sov_rows.append(
            f"<div class='sov-row'>"
            f"<div class='sov-label'>{escape_html(item.get('name'))}{tag}</div>"
            f"<div class='bar-track'><div class='{cls}' style='width:{min(max(pct, 0), 100):.1f}%'></div></div>"
            f"<div class='sov-val'>{pct:.1f}% <span class='muted'>({item.get('mentions', 0)})</span></div>"
            f"</div>"
        )
    sov_html = "".join(sov_rows) or "<p class='muted'>No unbranded prompt runs recorded yet.</p>"

    # Prioritized Gaps
    gap_rows = []
    for g in (gaps.get("items") or [])[:25]:
        pr = g.get("priority") or "P2"
        tone = "fail" if pr == "P0" else ("warn" if pr == "P1" else "neutral")
        gap_rows.append(
            f"<tr><td>{_badge(pr, tone)}</td>"
            f"<td><span class='cat'>{escape_html(g.get('category'))}</span></td>"
            f"<td><strong>{escape_html(g.get('title'))}</strong><div class='sub'>{escape_html(g.get('detail'))}</div></td>"
            f"<td>{escape_html(g.get('action'))}</td></tr>"
        )
    gaps_html = "".join(gap_rows) or "<tr><td colspan='4' class='muted'>No open action gaps yet.</td></tr>"

    # Fan-out queries + retrieved-but-dropped own pages
    fanouts = (visibility.get("top_fanout_queries") or []) + (retrieval.get("top_fanout_queries") or [])
    seen_fq = set()
    fanout_chips = []
    for fq in fanouts:
        q = fq.get("query") or ""
        if q and q not in seen_fq:
            seen_fq.add(q)
            fanout_chips.append(f"<span class='chip'>{escape_html(q)} <b>{fq.get('count', 1)}x</b></span>")
        if len(fanout_chips) >= 24:
            break
    fanout_html = "".join(fanout_chips) or "<p class='muted'>Capture ChatGPT/Perplexity network JSONs and run scripts/analyze_retrieval.py to see hidden fan-out search queries.</p>"

    dropped = (visibility.get("dropped_own_pages") or []) + (retrieval.get("dropped_own_pages") or [])
    drop_rows = []
    seen_dp = set()
    for d in dropped:
        du = d.get("url") or ""
        if not du or du in seen_dp:
            continue
        seen_dp.add(du)
        beaten = d.get("beaten_by") or d.get("beaten_by_urls") or []
        drop_rows.append(
            f"<tr><td><a href='{escape_html(du)}' target='_blank' rel='noreferrer'>{escape_html(du)}</a></td>"
            f"<td>{escape_html(d.get('drop_count', 1))}x</td>"
            f"<td>{', '.join(escape_html(b) for b in beaten[:3]) or '—'}</td></tr>"
        )
    dropped_html = "".join(drop_rows) or "<tr><td colspan='3' class='muted'>None detected yet.</td></tr>"

    # Hallucinations
    hal_rows = []
    for h in (hallucinations.get("items") or [])[:20]:
        hal_rows.append(
            f"<tr><td>{escape_html(h.get('date'))}</td><td><code>{escape_html(h.get('engine'))}</code></td>"
            f"<td>{escape_html(h.get('prompt'))}</td><td><strong>{escape_html(h.get('issue'))}</strong></td></tr>"
        )
    hal_html = "".join(hal_rows) or "<tr><td colspan='4' class='muted'>No factual errors or hallucinations recorded.</td></tr>"

    # Optional conditional cards for connected GSC, Backlinks, and AI Referral Traffic
    optional_cards_html = ""
    if gsc.get("top_pages") or gsc.get("google_winners_not_cited_by_ai"):
        gsc_rows = []
        for gp in (gsc.get("google_winners_not_cited_by_ai") or gsc.get("top_pages") or [])[:15]:
            gsc_rows.append(
                f"<tr><td><a href='{escape_html(gp.get('url'))}' target='_blank' rel='noreferrer'>{escape_html(gp.get('url'))}</a></td>"
                f"<td>{escape_html(gp.get('impressions', 0))}</td><td>{escape_html(gp.get('clicks', 0))}</td>"
                f"<td>{escape_html(gp.get('position', '—'))}</td></tr>"
            )
        optional_cards_html += (
            "<div class='card'><h2>Google Search Console — High-Impression Pages Not Yet Cited by AI</h2>"
            "<table><thead><tr><th>Page URL</th><th style='width:110px'>Impressions</th><th style='width:90px'>Clicks</th><th style='width:90px'>Avg Pos</th></tr></thead>"
            f"<tbody>{''.join(gsc_rows)}</tbody></table></div>"
        )

    if backlinks.get("domain"):
        bl_rows = []
        for rd in (backlinks.get("quality_referring_domains") or [])[:15]:
            bl_rows.append(
                f"<tr><td><strong>{escape_html(rd.get('domain'))}</strong></td>"
                f"<td>{escape_html(rd.get('rank', 0))}</td><td>{escape_html(rd.get('backlinks', 0))}</td>"
                f"<td>{escape_html(rd.get('dofollow', 0))}</td></tr>"
            )
        bl_tbody = "".join(bl_rows) or "<tr><td colspan='4' class='muted'>No referring domains sampled.</td></tr>"
        optional_cards_html += (
            f"<div class='card'><h2>Backlinks &amp; Authority (DataForSEO)</h2>"
            f"<p class='muted'>Domain Rank: <strong>{escape_html(backlinks.get('domain_rank', 0))}</strong> · "
            f"Total Backlinks: <strong>{escape_html(backlinks.get('total_backlinks', 0))}</strong> · "
            f"Referring Domains: <strong>{escape_html(backlinks.get('referring_domains_total', 0))}</strong> · "
            f"Sampled Quality: <strong>{escape_html(backlinks.get('quality_domains_sampled', 0))}</strong> · "
            f"Filtered Noise: <strong>{escape_html(backlinks.get('noise_domains_sampled', 0))}</strong></p>"
            "<table><thead><tr><th>Quality Referring Domain</th><th style='width:90px'>Rank</th><th style='width:100px'>Backlinks</th><th style='width:100px'>Dofollow</th></tr></thead>"
            f"<tbody>{bl_tbody}</tbody></table></div>"
        )

    if ai_referrals.get("total_ai_sessions"):
        ref_rows = []
        for r in (ai_referrals.get("top_landing_pages") or [])[:15]:
            ref_rows.append(
                f"<tr><td>{_badge(r.get('engine', 'AI'), 'info')}</td>"
                f"<td><code>{escape_html(r.get('landing_page', '/'))}</code></td>"
                f"<td><strong>{escape_html(r.get('sessions', 0))}</strong></td>"
                f"<td>{escape_html(r.get('conversions', 0))}</td></tr>"
            )
        optional_cards_html += (
            f"<div class='card'><h2>AI Referral Traffic (GA4 / Analytics)</h2>"
            f"<p class='muted'>Total AI-referred sessions: <strong>{escape_html(ai_referrals.get('total_ai_sessions', 0))}</strong> · "
            f"Conversions: <strong>{escape_html(ai_referrals.get('total_conversions', 0))}</strong></p>"
            "<table><thead><tr><th style='width:130px'>Engine</th><th>Landing Page</th><th style='width:100px'>Sessions</th><th style='width:110px'>Conversions</th></tr></thead>"
            f"<tbody>{''.join(ref_rows)}</tbody></table></div>"
        )

    if dir_targets.get("directories"):
        dt_rows = []
        for d in (dir_targets.get("directories") or [])[:25]:
            lt = str(d.get("link_type") or "")
            lt_badge = _badge(lt, "ok") if lt.lower() == "dofollow" else _badge(lt or "—", "neutral")
            ai_cell = _badge(f"AI Cited ({d.get('ai_citation_count', 1)}x)", "info") if d.get("ai_cited_in_niche") else "<span class='muted'>—</span>"
            dt_rows.append(
                f"<tr><td><a href='{escape_html(d.get('url'))}' target='_blank' rel='noreferrer'><strong>{escape_html(d.get('name'))}</strong></a>"
                f"<div class='sub'>{escape_html((d.get('description') or '')[:120])}</div></td>"
                f"<td><strong>{escape_html(d.get('domain_rating', 0))}</strong></td>"
                f"<td>{lt_badge}</td>"
                f"<td>{escape_html(d.get('pricing', ''))}</td>"
                f"<td><span class='badge badge-neutral'>{escape_html(d.get('category', ''))}</span></td>"
                f"<td>{ai_cell}</td></tr>"
            )
        dt_tbody = "".join(dt_rows)
        optional_cards_html += (
            f"<div class='card'><h2>High-Authority Backlink &amp; Directory Submission Targets</h2>"
            f"<p class='muted'>Matched <strong>{escape_html(dir_targets.get('shortlist_count', 0))}</strong> targets from "
            f"<strong>{escape_html(dir_targets.get('catalog_total', 0))}</strong> open-source directories "
            f"(AI-cited in niche: <strong>{escape_html(dir_targets.get('ai_cited_matches', 0))}</strong> · "
            f"Already-linked skipped: <strong>{escape_html(dir_targets.get('skipped_already_linked', 0))}</strong>). "
            f"Full submission kit in <code>aeo/offsite/backlink-directories.md</code>.</p>"
            "<table><thead><tr><th>Directory</th><th style='width:65px'>DR</th><th style='width:100px'>Link</th><th style='width:95px'>Pricing</th><th style='width:155px'>Category</th><th style='width:125px'>AI Signal</th></tr></thead>"
            f"<tbody>{dt_tbody}</tbody></table></div>"
        )

    # Cited URLs JSON embedded cleanly for instant client-side search & channel filtering
    cited_urls_json = json.dumps(citations.get("urls") or [], ensure_ascii=False).replace("</", "<\\/")
    sg_sum = site_graph.get("summary") or {}

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Local AEO Report — {escape_html(brand)}</title>
<style>
  :root {{
    --bg: #0b0d10; --panel: #12151b; --border: #232833; --text: #edf0f5;
    --muted: #8b95a5; --accent: #f4f6fa; --ok: #22c55e; --warn: #f59e0b; --fail: #ef4444; --info: #38bdf8;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
  .wrap {{ max-width: 1180px; margin: 0 auto; padding: 32px 20px 64px; }}
  header {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; border-bottom: 1px solid var(--border); padding-bottom: 20px; margin-bottom: 24px; flex-wrap: wrap; }}
  h1 {{ margin: 0; font-size: 24px; font-weight: 600; letter-spacing: -0.02em; }}
  h2 {{ margin: 0 0 14px; font-size: 16px; font-weight: 600; letter-spacing: -0.01em; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  .sub {{ color: var(--muted); font-size: 12px; margin-top: 2px; word-break: break-word; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 22px; }}
  .card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 18px; margin-bottom: 18px; }}
  .kpi-label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
  .kpi-val {{ font-size: 28px; font-weight: 600; margin-top: 6px; letter-spacing: -0.02em; }}
  .kpi-note {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 10px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ color: var(--muted); font-weight: 500; font-size: 12px; text-transform: uppercase; letter-spacing: 0.03em; }}
  a {{ color: #93c5fd; text-decoration: none; word-break: break-all; }}
  a:hover {{ text-decoration: underline; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; background: #1a1f28; padding: 2px 6px; border-radius: 4px; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 5px; font-size: 11px; font-weight: 600; border: 1px solid var(--border); }}
  .badge-ok {{ background: rgba(34,197,94,.12); color: #4ade80; border-color: rgba(34,197,94,.3); }}
  .badge-warn {{ background: rgba(245,158,11,.12); color: #fbbf24; border-color: rgba(245,158,11,.3); }}
  .badge-fail {{ background: rgba(239,68,68,.12); color: #f87171; border-color: rgba(239,68,68,.3); }}
  .badge-info {{ background: rgba(56,189,248,.12); color: #7dd3fc; border-color: rgba(56,189,248,.3); }}
  .badge-neutral {{ background: #1a1f28; color: #cbd5e1; }}
  .sov-row {{ display: grid; grid-template-columns: 180px 1fr 90px; align-items: center; gap: 12px; margin-bottom: 10px; font-size: 13px; }}
  .bar-track {{ height: 9px; background: #1c212b; border-radius: 99px; overflow: hidden; }}
  .bar-fill {{ height: 100%; background: #64748b; border-radius: 99px; }}
  .bar-own {{ background: #38bdf8; }}
  .sov-val {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .toolbar {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 14px; }}
  .toolbar input {{ background: #0d1015; border: 1px solid var(--border); color: var(--text); padding: 7px 10px; border-radius: 7px; font-size: 13px; min-width: 240px; }}
  .pill {{ background: #171b24; border: 1px solid var(--border); color: var(--muted); padding: 6px 10px; border-radius: 7px; font-size: 12px; cursor: pointer; }}
  .pill.active {{ background: var(--accent); color: #0b0d10; border-color: var(--accent); font-weight: 600; }}
  .chip {{ display: inline-block; background: #171b24; border: 1px solid var(--border); padding: 5px 10px; border-radius: 7px; font-size: 12px; margin: 0 6px 6px 0; }}
  .cat {{ font-size: 11px; color: var(--muted); font-family: ui-monospace, monospace; }}
  footer {{ margin-top: 32px; text-align: center; color: var(--muted); font-size: 12px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Local AEO Report — {escape_html(brand)}</h1>
      <div class="muted">{escape_html(domain)} · Generated {escape_html(now_iso())} · Weelkit Open AEO Skill</div>
    </div>
    <div>{_badge(f"Stage {readiness.get('stage', 0)}/4: {stage_name}", "ok" if (readiness.get("stage") or 0) >= 3 else "warn")}</div>
  </header>

  <div class="grid-4">
    <div class="card">
      <div class="kpi-label">AI Readiness Score</div>
      <div class="kpi-val">{escape_html(score if score is not None else '—')}/100</div>
      <div class="kpi-note">Site crawl: {sg_sum.get('broken_pages', 0)} broken · {sg_sum.get('orphan_pages', 0)} orphans · {sg_sum.get('thin_or_csr_pages', 0)} thin/CSR</div>
    </div>
    <div class="card">
      <div class="kpi-label">Unbranded Discovery Mention</div>
      <div class="kpi-val">{unb.get('mention_rate_pct', 0.0)}%</div>
      <div class="kpi-note">{unb.get('runs', 0)} unbranded runs · Cited {unb.get('citation_rate_pct', 0.0)}% · Recommended {unb.get('recommendation_rate_pct', 0.0)}%</div>
    </div>
    <div class="card">
      <div class="kpi-label">Brand Recall & Accuracy</div>
      <div class="kpi-val">{br.get('mention_rate_pct', 0.0)}%</div>
      <div class="kpi-note">{br.get('runs', 0)} brand-probe runs · {hallucinations.get('count', 0)} factual error(s) logged</div>
    </div>
    <div class="card">
      <div class="kpi-label">Unique Cited URLs</div>
      <div class="kpi-val">{citations.get('unique_urls', 0)}</div>
      <div class="kpi-note">{citations.get('unique_domains', 0)} domains · {citations.get('total_citations', 0)} total citations</div>
    </div>
  </div>

  <div class="card">
    <h2>Prioritized Action Queue</h2>
    <table>
      <thead><tr><th style="width:70px">Prio</th><th style="width:140px">Area</th><th>Issue</th><th>Concrete Fix</th></tr></thead>
      <tbody>{gaps_html}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>Competitor Share of Voice (Unbranded Buyer Prompts)</h2>
    {sov_html}
  </div>

  <div class="card">
    <h2>Exact Cited URLs &amp; Community Threads</h2>
    <div class="toolbar">
      <input id="citeSearch" type="search" placeholder="Filter domain, URL, subreddit, or prompt..." />
      <button class="pill active" data-filter="all">All</button>
      <button class="pill" data-filter="brand_missing">Brand Missing</button>
      <button class="pill" data-filter="reddit">Reddit</button>
      <button class="pill" data-filter="youtube">YouTube</button>
      <button class="pill" data-filter="linkedin">LinkedIn</button>
      <button class="pill" data-filter="review_directory">Directories</button>
      <button class="pill" data-filter="own_site">Own Site</button>
    </div>
    <table>
      <thead><tr><th>URL &amp; Title</th><th style="width:130px">Channel</th><th style="width:90px">Cites</th><th style="width:140px">Brand Gap</th><th>Engines &amp; Prompts</th></tr></thead>
      <tbody id="citeBody"></tbody>
    </table>
  </div>

  <div class="card">
    <h2>Live AI Bot Probes (Stage 1 Access)</h2>
    <table>
      <thead><tr><th>Agent</th><th>Role</th><th>robots.txt</th><th>HTTP</th><th>Status</th></tr></thead>
      <tbody>{bot_table_html}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>Observed Search Fan-Out Queries &amp; Retrieved-but-Dropped Own Pages</h2>
    <div style="margin-bottom:14px">{fanout_html}</div>
    <table>
      <thead><tr><th>Own Page Retrieved then Dropped</th><th style="width:90px">Drops</th><th>Beaten By (Cited Instead)</th></tr></thead>
      <tbody>{dropped_html}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>Factual Accuracy &amp; Hallucination Log</h2>
    <table>
      <thead><tr><th style="width:105px">Date</th><th style="width:110px">Engine</th><th>Prompt</th><th>Logged Error</th></tr></thead>
      <tbody>{hal_html}</tbody>
    </table>
  </div>

  {optional_cards_html}

  <footer>Generated locally by Weelkit Open AEO Skill (MIT) — local-first, extensible with your own keys and MCPs.</footer>
</div>

<script>
const CITED_URLS = {cited_urls_json};
let activeFilter = "all";
const searchEl = document.getElementById("citeSearch");
const tbody = document.getElementById("citeBody");

function esc(s) {{
  return String(s || "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]));
}}
function renderCites() {{
  const q = (searchEl.value || "").toLowerCase().trim();
  const rows = CITED_URLS.filter(u => {{
    if (activeFilter === "brand_missing" && u.brand_gap !== "brand_missing") return false;
    if (activeFilter === "own_site" && !u.is_own_site) return false;
    if (["reddit","youtube","linkedin","review_directory"].includes(activeFilter) && u.channel !== activeFilter) return false;
    if (!q) return true;
    return [u.url, u.domain, u.title, u.subchannel, ...(u.prompts || [])].join(" ").toLowerCase().includes(q);
  }});
  if (!rows.length) {{
    tbody.innerHTML = '<tr><td colspan="5" class="muted">No matching cited URLs yet.</td></tr>';
    return;
  }}
  tbody.innerHTML = rows.slice(0, 150).map(u => {{
    const gapTone = u.brand_gap === "own_site" ? "ok" : (u.brand_gap === "brand_missing" ? "fail" : "warn");
    const gapLabel = (u.brand_gap || "").replace(/_/g, " ");
    const chLabel = u.subchannel && u.channel === "reddit" ? u.subchannel : u.channel;
    return `<tr>
      <td><a href="${{esc(u.url)}}" target="_blank" rel="noreferrer">${{esc(u.title || u.url)}}</a><div class="sub">${{esc(u.url)}}</div></td>
      <td><span class="badge badge-neutral">${{esc(chLabel)}}</span><div class="sub">${{esc(u.format)}}</div></td>
      <td><strong>${{esc(u.citations)}}</strong></td>
      <td><span class="badge badge-${{gapTone}}">${{esc(gapLabel)}}</span></td>
      <td><code>${{esc((u.engines || []).join(", "))}}</code><div class="sub">${{esc((u.prompts || []).slice(0,2).join(" · "))}}</div></td>
    </tr>`;
  }}).join("");
}}
document.querySelectorAll(".pill").forEach(btn => {{
  btn.addEventListener("click", () => {{
    document.querySelectorAll(".pill").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    activeFilter = btn.dataset.filter;
    renderCites();
  }});
}});
searchEl.addEventListener("input", renderCites);
renderCites();
</script>
</body>
</html>
"""
    out_path = ws / "report.html"
    out_path.write_text(html, encoding="utf-8")
    return out_path


def main() -> int:
    ap = argparse.ArgumentParser(description="Build standalone interactive HTML AEO report (aeo/report.html).")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    args = ap.parse_args()

    out = build_html_report(args.workspace)
    print(f"Built local interactive dashboard -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
