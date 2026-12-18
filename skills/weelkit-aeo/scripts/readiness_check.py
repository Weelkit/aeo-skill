#!/usr/bin/env python3
"""Full 4-Stage AI Agent Readiness & Technical AEO Checker (Zero API Keys).

Checks:
  Stage 1 (Access): HTTPS, no WAF/Cloudflare wall, robots.txt live search bots vs
                    training bots, live 5-bot HTTP probes (OAI-SearchBot, ChatGPT-User,
                    Claude-SearchBot, ClaudeBot, PerplexityBot).
  Stage 2 (Discovery): sitemap.xml + <lastmod> freshness, canonical integrity,
                       server-rendered internal links, optional /llms.txt & /llms-full.txt.
  Stage 3 (Comprehension): no-JS SSR word count, heading & metadata clarity,
                           Schema.org JSON-LD validation, semantic HTML landmarks,
                           text-to-HTML ratio, optional Markdown content negotiation.
  Stage 4 (Agent Protocols, optional): /.well-known/mcp, OpenAPI/api-catalog,
                                       A2A agent.json, agent-skills/OAuth, Link headers, RSS/Atom.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from _aeo_common import (
    SEARCH_AGENT_SPECS,
    TRAINING_BOT_TOKENS,
    ensure_workspace,
    evaluate_robots_for_agent,
    fetch_url,
    is_bot_blocked,
    is_html_response,
    is_same_site,
    normalize_domain,
    normalize_public_url,
    now_iso,
    parse_html_page,
    parse_robots_txt,
    write_json,
)


def _extract_sitemap_urls(xml_text: str, limit: int = 200) -> Tuple[List[str], List[str], List[str]]:
    """Return (urls, child_sitemaps, lastmods) from sitemap XML cleanly."""
    urls: List[str] = []
    child_sitemaps: List[str] = []
    lastmods: List[str] = []
    if not xml_text or "<" not in xml_text:
        return urls, child_sitemaps, lastmods
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        # Regex fallback for slightly malformed XML
        for loc in re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", xml_text, re.IGNORECASE):
            if loc.lower().endswith(".xml") and "sitemap" in loc.lower():
                child_sitemaps.append(loc)
            elif len(urls) < limit:
                urls.append(loc)
        lastmods = re.findall(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", xml_text, re.IGNORECASE)[:50]
        return urls, child_sitemaps, lastmods

    def _local(tag: str) -> str:
        return tag.split("}", 1)[-1].lower()

    root_name = _local(root.tag)
    if root_name == "sitemapindex":
        for child in root:
            if _local(child.tag) == "sitemap":
                for sub in child:
                    if _local(sub.tag) == "loc" and sub.text:
                        child_sitemaps.append(sub.text.strip())
                    elif _local(sub.tag) == "lastmod" and sub.text:
                        lastmods.append(sub.text.strip())
    elif root_name == "urlset":
        for child in root:
            if _local(child.tag) == "url":
                for sub in child:
                    if _local(sub.tag) == "loc" and sub.text and len(urls) < limit:
                        urls.append(sub.text.strip())
                    elif _local(sub.tag) == "lastmod" and sub.text and len(lastmods) < 50:
                        lastmods.append(sub.text.strip())
    return urls, child_sitemaps, lastmods


def _is_valid_json_body(headers: Dict[str, str], body_text: str) -> bool:
    s = (body_text or "").strip()
    if len(s) < 2 or s[0] not in ("{", "["):
        return False
    if is_html_response(headers, s):
        return False
    try:
        json.loads(s)
        return True
    except Exception:
        return False


def _probe_single_agent(spec: Dict[str, str], final_url: str, robots_rules: Dict[str, Any]) -> Dict[str, Any]:
    path = urllib.parse.urlparse(final_url).path or "/"
    robots_allowed, robots_rule = evaluate_robots_for_agent(robots_rules, spec["agent"], path)
    resp = fetch_url(final_url, user_agent=spec["user_agent"], timeout=8.0, max_bytes=128_000)
    if resp.status == 0:
        return {
            "agent": spec["agent"],
            "operator": spec["operator"],
            "purpose": spec["purpose"],
            "robots_allowed": robots_allowed,
            "robots_rule": robots_rule,
            "http_status": 0,
            "blocked_by_waf": False,
            "reachable": False,
            "detail": f"Connection failed or timed out ({resp.error})",
        }
    blocked = is_bot_blocked(resp.status, resp.headers, resp.text)
    reachable = (200 <= resp.status < 400) and not blocked
    if blocked:
        detail = f"HTTP {resp.status} (blocked by WAF or bot challenge)"
    elif reachable:
        detail = f"HTTP {resp.status} ({resp.elapsed_ms}ms, reachable)"
    else:
        detail = f"HTTP {resp.status} (rejected request)"
    return {
        "agent": spec["agent"],
        "operator": spec["operator"],
        "purpose": spec["purpose"],
        "robots_allowed": robots_allowed,
        "robots_rule": robots_rule,
        "http_status": resp.status,
        "blocked_by_waf": blocked,
        "reachable": reachable,
        "detail": detail,
    }


def _build_stage(stage_num: int, sid: str, name: str, tagline: str, required_for_core: bool, checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    passed_core = True
    passed_count = 0
    total_count = 0
    for ch in checks:
        if not ch.get("optional"):
            total_count += 1
            if ch["status"] == "pass":
                passed_count += 1
            else:
                passed_core = False
        elif not required_for_core:
            total_count += 1
            if ch["status"] == "pass":
                passed_count += 1
    if not required_for_core:
        passed_core = passed_count > 0
    return {
        "stage": stage_num,
        "id": sid,
        "name": name,
        "tagline": tagline,
        "required_for_core": required_for_core,
        "passed": passed_core,
        "passed_count": passed_count,
        "total_count": total_count,
        "checks": checks,
    }


def _weelkit_external_crosscheck(target_url: str) -> Optional[Dict[str, Any]]:
    """Optional zero-auth cross-check against Weelkit's public external prober."""
    try:
        payload = json.dumps({"url": target_url}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.weelkit.com/api/v1/free-tools/agent-readiness",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Weelkit-Open-AEO-Skill/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=18) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return {
                "score": data.get("score"),
                "stage": (data.get("details") or {}).get("stage"),
                "stage_name": (data.get("details") or {}).get("stageName"),
                "summary": data.get("summary"),
                "agent_probes": (data.get("details") or {}).get("agentProbes", []),
            }
    except Exception as exc:
        return {"error": str(exc)}


def run_readiness_audit(
    raw_url: str,
    *,
    allow_private: bool = False,
    external_crosscheck: bool = False,
) -> Dict[str, Any]:
    target_url = normalize_public_url(raw_url, allow_private=allow_private)
    primary = fetch_url(target_url, timeout=14.0, max_bytes=2_000_000)
    if primary.status == 0:
        raise RuntimeError(f"Could not fetch {target_url}: {primary.error}")

    final_url = primary.final_url or target_url
    parsed_final = urllib.parse.urlparse(final_url)
    origin = f"{parsed_final.scheme}://{parsed_final.netloc}"
    domain = normalize_domain(final_url)

    primary_text = primary.text
    page = parse_html_page(primary_text, base_url=final_url)
    primary_waf = is_bot_blocked(primary.status, primary.headers, primary_text)
    raw_html_kb = round(len(primary.body) / 1024, 1)
    text_ratio = round((len(page.visible_text) / max(len(primary_text), 1)) * 100, 1)

    internal_links = [
        u for u, _ in page.links if is_same_site(u, domain)
    ]
    internal_links = list(dict.fromkeys(internal_links))

    # Fetch robots.txt first so live probes can pair HTTP status with robots policy
    robots_resp = fetch_url(origin + "/robots.txt", timeout=8.0, max_bytes=256_000)
    robots_found = 200 <= robots_resp.status < 300 and not is_html_response(robots_resp.headers, robots_resp.text)
    robots_rules = parse_robots_txt(robots_resp.text) if robots_found else {}
    robots_sitemaps = (
        re.findall(r"(?im)^sitemap:\s*(\S+)", robots_resp.text) if robots_found else []
    )

    # Parallel probes for bots, sitemap, llms.txt, llms-full.txt, markdown negotiation, and protocols
    def _fetch_sitemap() -> Dict[str, Any]:
        candidates = list(dict.fromkeys(robots_sitemaps + [origin + "/sitemap.xml", origin + "/sitemap_index.xml"]))
        for sm_url in candidates:
            r = fetch_url(sm_url, timeout=9.0, max_bytes=1_500_000)
            if 200 <= r.status < 300 and not is_html_response(r.headers, r.text):
                urls, children, lastmods = _extract_sitemap_urls(r.text, limit=250)
                if children and not urls:
                    # Fetch up to 2 child sitemaps to confirm URL count & lastmod
                    for child_url in children[:2]:
                        cr = fetch_url(child_url, timeout=8.0, max_bytes=1_000_000)
                        if 200 <= cr.status < 300:
                            cu, _, cl = _extract_sitemap_urls(cr.text, limit=150)
                            urls.extend(cu)
                            lastmods.extend(cl)
                if urls or children:
                    return {
                        "found": True,
                        "url": sm_url,
                        "url_count": len(urls),
                        "child_sitemaps": children[:10],
                        "sample_urls": urls[:100],
                        "has_lastmod": len(lastmods) > 0,
                        "latest_lastmod": max(lastmods) if lastmods else "",
                    }
        return {
            "found": False,
            "url": origin + "/sitemap.xml",
            "url_count": 0,
            "child_sitemaps": [],
            "sample_urls": [],
            "has_lastmod": False,
            "latest_lastmod": "",
        }

    def _fetch_llms(path: str) -> Dict[str, Any]:
        r = fetch_url(origin + path, timeout=6.0, max_bytes=256_000)
        ok = (
            200 <= r.status < 300
            and len(r.text.strip()) >= 40
            and not is_html_response(r.headers, r.text)
        )
        return {
            "found": ok,
            "url": origin + path,
            "status": r.status,
            "bytes": len(r.body) if ok else 0,
            "link_count": len(re.findall(r"https?://", r.text)) if ok else 0,
        }

    def _probe_markdown() -> Dict[str, Any]:
        r = fetch_url(
            final_url,
            headers={"Accept": "text/markdown, text/plain;q=0.9, text/html;q=0.5"},
            timeout=6.0,
            max_bytes=64_000,
        )
        ct = r.headers.get("content-type", "").lower()
        ok = (200 <= r.status < 300) and ("text/markdown" in ct or "text/x-markdown" in ct)
        return {"supported": ok, "content_type": ct}

    def _probe_json_paths(paths: List[str], accept: str = "application/json") -> Dict[str, Any]:
        for p in paths:
            r = fetch_url(origin + p, headers={"Accept": accept}, timeout=5.0, max_bytes=64_000)
            if 200 <= r.status < 300 and _is_valid_json_body(r.headers, r.text):
                return {"found": True, "url": origin + p}
        return {"found": False, "url": ""}

    def _probe_feed() -> Dict[str, Any]:
        if page.feeds:
            return {"found": True, "url": page.feeds[0]}
        for p in ("/feed.xml", "/rss.xml", "/atom.xml", "/feed"):
            r = fetch_url(origin + p, timeout=5.0, max_bytes=64_000)
            low = r.text[:500].lower()
            if 200 <= r.status < 300 and ("<rss" in low or "<feed" in low or "application/rss" in r.headers.get("content-type", "").lower()):
                return {"found": True, "url": origin + p}
        return {"found": False, "url": ""}

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        bot_futs = [pool.submit(_probe_single_agent, spec, final_url, robots_rules) for spec in SEARCH_AGENT_SPECS]
        sm_fut = pool.submit(_fetch_sitemap)
        llms_fut = pool.submit(_fetch_llms, "/llms.txt")
        llms_full_fut = pool.submit(_fetch_llms, "/llms-full.txt")
        md_fut = pool.submit(_probe_markdown)
        mcp_fut = pool.submit(_probe_json_paths, ["/.well-known/mcp/server-card.json", "/.well-known/mcp.json"])
        api_fut = pool.submit(_probe_json_paths, ["/.well-known/api-catalog", "/openapi.json", "/.well-known/openapi.json"], "application/linkset+json, application/json")
        a2a_fut = pool.submit(_probe_json_paths, ["/.well-known/agent-card.json", "/.well-known/agent.json"])
        oauth_fut = pool.submit(_probe_json_paths, ["/.well-known/agent-skills/index.json", "/.well-known/oauth-protected-resource", "/.well-known/openid-configuration"])
        feed_fut = pool.submit(_probe_feed)

        agent_probes = [f.result() for f in bot_futs]
        sitemap_info = sm_fut.result()
        llms_info = llms_fut.result()
        llms_full_info = llms_full_fut.result()
        md_info = md_fut.result()
        mcp_info = mcp_fut.result()
        api_info = api_fut.result()
        a2a_info = a2a_fut.result()
        oauth_info = oauth_fut.result()
        feed_info = feed_fut.result()

    # Training bots matrix (informational — site owners may intentionally opt out of training while allowing search)
    training_policy = []
    for bot_tok, desc in TRAINING_BOT_TOKENS:
        allowed, rule = evaluate_robots_for_agent(robots_rules, bot_tok, "/")
        training_policy.append({"agent": bot_tok, "purpose": desc, "allowed": allowed, "rule": rule})

    # Evaluate Stage 1..4 checks
    https_ok = parsed_final.scheme == "https" and (200 <= primary.status < 400)
    no_waf_wall = not primary_waf and (200 <= primary.status < 400)
    blocked_robots_search = [p["agent"] for p in agent_probes if not p["robots_allowed"]]
    robots_live_ok = len(blocked_robots_search) == 0
    reachable_bots = [p for p in agent_probes if p["reachable"]]
    live_probes_ok = len(reachable_bots) == len(agent_probes)

    stage1_checks = [
        {
            "id": "https_ok",
            "name": "HTTPS reachable",
            "status": "pass" if https_ok else "fail",
            "optional": False,
            "detail": f"HTTP {primary.status} over {parsed_final.scheme.upper()} ({primary.elapsed_ms}ms)" if https_ok else f"HTTP {primary.status} over {parsed_final.scheme.upper()}",
            "fix": "Serve the site over HTTPS with a valid TLS certificate and return HTTP 200 on canonical pages.",
        },
        {
            "id": "no_waf_wall",
            "name": "No WAF or bot challenge wall",
            "status": "pass" if no_waf_wall else "fail",
            "optional": False,
            "detail": "Homepage served clean HTML without bot interstitials" if no_waf_wall else f"Blocked or challenged (HTTP {primary.status})",
            "fix": "Allowlist verified AI retrieval crawlers (OAI-SearchBot, ChatGPT-User, Claude-SearchBot, ClaudeBot, PerplexityBot) in Cloudflare/WAF Bot Fight rules instead of returning JS challenges or 403s.",
        },
        {
            "id": "robots_live_agents",
            "name": "robots.txt allows AI search bots",
            "status": "pass" if robots_live_ok else "fail",
            "optional": False,
            "detail": (
                "All 5 live AI search/retrieval bots allowed in robots.txt"
                if robots_live_ok
                else f"robots.txt blocks live retrieval bots: {', '.join(blocked_robots_search)}"
            ),
            "fix": "Explicitly allow OAI-SearchBot, ChatGPT-User, Claude-SearchBot, ClaudeBot, and PerplexityBot in /robots.txt (you can still Disallow GPTBot or CCBot separately if you want to opt out of training).",
        },
        {
            "id": "live_agent_probes",
            "name": "Live multi-bot HTTP probes",
            "status": "pass" if live_probes_ok else "fail",
            "optional": False,
            "detail": f"{len(reachable_bots)}/{len(agent_probes)} AI search agents reached the page cleanly",
            "fix": "Inspect the failing agents in agent_probes and remove CDN/WAF rules blocking those User-Agents.",
        },
    ]

    canonical_ok = bool(page.canonical) and is_same_site(page.canonical, domain) and "noindex" not in page.meta_robots
    links_ok = len(internal_links) >= 3
    stage2_checks = [
        {
            "id": "sitemap_xml",
            "name": "XML sitemap discoverable",
            "status": "pass" if sitemap_info["found"] else "fail",
            "optional": False,
            "detail": (
                f"{sitemap_info['url']} ({sitemap_info['url_count']} URLs sampled"
                + (f", latest lastmod {sitemap_info['latest_lastmod']}" if sitemap_info["latest_lastmod"] else ", missing <lastmod>")
                + ")"
                if sitemap_info["found"]
                else "No valid XML sitemap found at /sitemap.xml or robots.txt"
            ),
            "fix": "Publish a valid /sitemap.xml listing canonical public pages with accurate <lastmod> dates and reference it in /robots.txt.",
        },
        {
            "id": "canonical_integrity",
            "name": "Canonical & indexability signals",
            "status": "pass" if canonical_ok else "fail",
            "optional": False,
            "detail": (
                f"Canonical points to {page.canonical}"
                if canonical_ok
                else (
                    f"Page has meta robots '{page.meta_robots}'"
                    if "noindex" in page.meta_robots
                    else ("Missing <link rel='canonical'>" if not page.canonical else f"Canonical points off-domain: {page.canonical}")
                )
            ),
            "fix": "Add a self-referencing <link rel='canonical' href='...'> on every public page and ensure indexable pages do not send noindex.",
        },
        {
            "id": "internal_links",
            "name": "Server-rendered internal navigation links",
            "status": "pass" if links_ok else "fail",
            "optional": False,
            "detail": f"{len(internal_links)} internal <a href> links visible in raw HTML",
            "fix": "Render core navigation and key product/pricing/docs links as standard server-rendered <a href> elements rather than JS onClick handlers.",
        },
        {
            "id": "llms_txt",
            "name": "/llms.txt AI guide (optional)",
            "status": "pass" if llms_info["found"] else "info",
            "optional": True,
            "detail": (
                f"/llms.txt live ({llms_info['bytes']} bytes, {llms_info['link_count']} links)"
                + (" + /llms-full.txt live" if llms_full_info["found"] else "")
                if llms_info["found"]
                else "No /llms.txt found (optional, helps AI agents map your canonical docs, pricing, and positioning)"
            ),
            "fix": "Generate a concise /llms.txt at site root linking to your homepage, pricing, docs, comparisons, and product facts (use scripts/generate_assets.py).",
        },
    ]

    ssr_ok = page.word_count >= 120
    doc_structure_ok = bool(page.title) and bool(page.meta_description) and len(page.h1) >= 1
    jsonld_ok = len(page.json_ld_types) > 0 and len(page.json_ld_errors) == 0
    has_og = bool(page.og_tags.get("og:title") or page.og_tags.get("og:description"))
    landmarks_ok = ("main" in page.landmarks or "article" in page.landmarks) and has_og
    # Avoid false positives on clean Next.js/modern SSR pages with substantial visible copy (>=400 words)
    # unless raw HTML is truly bloated (>512 KB with <2% text signal).
    text_signal_ok = (text_ratio >= 1.5 or page.word_count >= 400) and not (raw_html_kb > 512 and text_ratio < 2.0)

    stage3_checks = [
        {
            "id": "ssr_content",
            "name": "Server-rendered content (no-JS)",
            "status": "pass" if ssr_ok else "fail",
            "optional": False,
            "detail": (
                f"{page.word_count} readable words in initial HTML ({raw_html_kb} KB)"
                if ssr_ok
                else f"Only {page.word_count} words in initial HTML — likely JS/CSR-only shell ({', '.join(page.csr_markers) or 'thin HTML'})"
            ),
            "fix": "Enable SSR or static pre-rendering (Next.js App Router SSR/SSG, Astro, Nuxt SSR) so AI crawlers receive full copy, pricing, and FAQs without running JavaScript.",
        },
        {
            "id": "document_structure",
            "name": "Title, meta description & H1 clarity",
            "status": "pass" if doc_structure_ok else "fail",
            "optional": False,
            "detail": (
                f"Title ({len(page.title)} chars), meta description ({len(page.meta_description)} chars), {len(page.h1)} H1(s), {len(page.h2)} H2(s)"
                if doc_structure_ok
                else f"Missing core metadata: title={'ok' if page.title else 'MISSING'}, description={'ok' if page.meta_description else 'MISSING'}, H1 count={len(page.h1)}"
            ),
            "fix": "Ensure every public page has a unique, factual <title>, clear <meta name='description'>, and one descriptive <h1> stating what you do.",
        },
        {
            "id": "json_ld",
            "name": "Schema.org JSON-LD structured data",
            "status": "pass" if jsonld_ok else "fail",
            "optional": False,
            "detail": (
                f"Valid JSON-LD types: {', '.join(page.json_ld_types)}"
                if jsonld_ok
                else (
                    "; ".join(page.json_ld_errors)
                    if page.json_ld_errors
                    else "No <script type='application/ld+json'> structured data found"
                )
            ),
            "fix": "Add valid JSON-LD (Organization with verified sameAs links, WebSite, Product/SoftwareApplication, FAQPage) matching visible page facts.",
        },
        {
            "id": "semantic_landmarks",
            "name": "Semantic HTML landmarks",
            "status": "pass" if landmarks_ok else "fail",
            "optional": False,
            "detail": f"Landmarks found: {', '.join(sorted(page.landmarks)) or 'none'}",
            "fix": "Wrap primary content inside <main> and <article> so extractors separate core facts from nav/footer boilerplate.",
        },
        {
            "id": "text_signal",
            "name": "Text-to-HTML signal ratio",
            "status": "pass" if text_signal_ok else "fail",
            "optional": False,
            "detail": f"{text_ratio}% visible text-to-HTML ratio ({raw_html_kb} KB raw HTML)",
            "fix": "Reduce inline JSON hydration bloat and oversized inline SVGs so visible text represents at least 5–15% of raw HTML.",
        },
        {
            "id": "markdown_negotiation",
            "name": "Markdown content negotiation (optional)",
            "status": "pass" if md_info["supported"] else "info",
            "optional": True,
            "detail": (
                f"Responds with {md_info['content_type']} when Accept: text/markdown is sent"
                if md_info["supported"]
                else "Returns HTML for Accept: text/markdown (optional optimization for token-efficient AI fetching)"
            ),
            "fix": "Optionally serve clean text/markdown when requests include Accept: text/markdown (or enable Cloudflare Markdown for Agents).",
        },
    ]

    link_header = primary.headers.get("link", "")
    has_link_signals = any(k in link_header.lower() for k in ("describedby", "service-desc", "alternate", "canonical"))

    stage4_checks = [
        {
            "id": "mcp_server_card",
            "name": "MCP server discovery card",
            "status": "pass" if mcp_info["found"] else "info",
            "optional": True,
            "detail": f"Found at {mcp_info['url']}" if mcp_info["found"] else "No /.well-known/mcp/server-card.json or /.well-known/mcp.json",
            "fix": "If you expose an MCP server, publish /.well-known/mcp/server-card.json.",
        },
        {
            "id": "api_catalog",
            "name": "OpenAPI / API catalog",
            "status": "pass" if api_info["found"] else "info",
            "optional": True,
            "detail": f"Found at {api_info['url']}" if api_info["found"] else "No /.well-known/api-catalog or /openapi.json",
            "fix": "If you have a public API, expose /openapi.json or /.well-known/api-catalog.",
        },
        {
            "id": "a2a_agent_card",
            "name": "A2A agent card",
            "status": "pass" if a2a_info["found"] else "info",
            "optional": True,
            "detail": f"Found at {a2a_info['url']}" if a2a_info["found"] else "No /.well-known/agent-card.json or /.well-known/agent.json",
            "fix": "Publish /.well-known/agent-card.json if your product exposes agent-to-agent endpoints.",
        },
        {
            "id": "agent_skills_oauth",
            "name": "Agent skills / OAuth discovery",
            "status": "pass" if oauth_info["found"] else "info",
            "optional": True,
            "detail": f"Found at {oauth_info['url']}" if oauth_info["found"] else "No /.well-known/agent-skills/index.json or OAuth metadata",
            "fix": "Expose OAuth/OIDC or agent-skills discovery metadata when agents authenticate to your API.",
        },
        {
            "id": "link_headers_signals",
            "name": "HTTP Link discovery headers",
            "status": "pass" if has_link_signals else "info",
            "optional": True,
            "detail": f"Link header present ({link_header[:120]})" if has_link_signals else "No machine-readable HTTP Link discovery headers",
            "fix": "Optionally send RFC 8288 Link headers pointing to canonical, sitemap, or OpenAPI docs.",
        },
        {
            "id": "rss_atom_feed",
            "name": "RSS or Atom feed",
            "status": "pass" if feed_info["found"] else "info",
            "optional": True,
            "detail": f"Feed discovered ({feed_info['url']})" if feed_info["found"] else "No RSS/Atom feed advertised",
            "fix": "Advertise an RSS/Atom feed in <head> so crawlers detect new guides and changelog entries immediately.",
        },
    ]

    stages = [
        _build_stage(1, "access", "Access", "AI agents can reach your site without crawler or firewall blocks.", True, stage1_checks),
        _build_stage(2, "discovery", "Discovery", "Agents can map your canonical pages via sitemaps and crawlable links.", True, stage2_checks),
        _build_stage(3, "comprehension", "Comprehension", "Agents can read core facts cleanly from raw HTML without JavaScript.", True, stage3_checks),
        _build_stage(4, "protocols", "Agent protocols", "Optional machine-readable endpoints (MCP, OpenAPI, feeds) for acting agents.", False, stage4_checks),
    ]

    level = 0
    if stages[0]["passed"]:
        level = 1
        if stages[1]["passed"]:
            level = 2
            if stages[2]["passed"]:
                level = 3
                if stages[3]["passed"]:
                    level = 4

    stage_labels = {
        4: ("Agent-Operable", f"{domain} passes every core access, discovery, and comprehension check and publishes machine-readable agent protocols."),
        3: ("Agent-Readable", f"{domain} is ready for AI search and reading agents. Agents can reach, discover, and parse pages cleanly without JavaScript."),
        2: ("Discoverable", f"AI agents can reach and discover {domain}, but comprehension gaps still limit reliable fact extraction."),
        1: ("Reachable", f"AI agents can reach {domain}, but discovery gaps keep key pages hidden."),
        0: ("Blocked", f"AI agents hit access or firewall barriers reaching {domain}. Fix Stage 1 before optimizing copy."),
    }
    stage_name, stage_summary = stage_labels[level]

    weights = {
        "https_ok": 8,
        "no_waf_wall": 12,
        "robots_live_agents": 12,
        "live_agent_probes": 12,
        "sitemap_xml": 8,
        "canonical_integrity": 6,
        "internal_links": 6,
        "ssr_content": 12,
        "document_structure": 5,
        "json_ld": 5,
        "semantic_landmarks": 3,
        "text_signal": 3,
        "llms_txt": 2,
        "markdown_negotiation": 2,
        "mcp_server_card": 2,
        "api_catalog": 1,
        "a2a_agent_card": 1,
        "agent_skills_oauth": 1,
        "link_headers_signals": 1,
        "rss_atom_feed": 1,
    }
    score = 0
    top_fixes: List[Dict[str, str]] = []
    for st in stages:
        for ch in st["checks"]:
            if ch["status"] == "pass":
                score += weights.get(ch["id"], 0)
            elif not ch.get("optional"):
                impact = "high" if (st["stage"] == 1 or ch["id"] == "ssr_content") else "medium"
                top_fixes.append({
                    "id": ch["id"],
                    "title": ch["name"],
                    "stage": st["name"],
                    "impact": impact,
                    "detail": ch["detail"],
                    "action": ch["fix"],
                })
    score = min(score, 100)
    if not no_waf_wall:
        score = min(score, 35)

    report: Dict[str, Any] = {
        "audited_at": now_iso(),
        "domain": domain,
        "target_url": final_url,
        "score": score,
        "stage": level,
        "stage_name": stage_name,
        "stage_summary": stage_summary,
        "stages": stages,
        "agent_probes": agent_probes,
        "training_bot_policy": training_policy,
        "top_fixes": top_fixes,
        "meta": {
            "http_status": primary.status,
            "response_ms": primary.elapsed_ms,
            "word_count": page.word_count,
            "text_to_html_ratio": text_ratio,
            "raw_html_kb": raw_html_kb,
            "title": page.title,
            "meta_description": page.meta_description,
            "h1": page.h1[:3],
            "json_ld_types": page.json_ld_types,
            "sitemap_url_count": sitemap_info["url_count"],
            "sitemap_has_lastmod": sitemap_info["has_lastmod"],
            "sitemap_latest_lastmod": sitemap_info["latest_lastmod"],
            "llms_txt_found": llms_info["found"],
            "llms_full_found": llms_full_info["found"],
            "markdown_supported": md_info["supported"],
            "internal_links_count": len(internal_links),
            "tables_count": page.tables_count,
            "redirect_chain": primary.redirect_chain,
        },
        "sitemap_sample_urls": sitemap_info["sample_urls"][:50],
    }

    if external_crosscheck:
        report["external_crosscheck"] = _weelkit_external_crosscheck(final_url)

    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Run a deterministic 4-stage AI Agent Readiness audit locally.")
    ap.add_argument("url", help="Target website URL (e.g., https://example.com)")
    ap.add_argument("--workspace", default="aeo", help="Output workspace directory (default: aeo)")
    ap.add_argument("--external-crosscheck", action="store_true", help="Also verify via Weelkit's public external prober (catches geo/WAF blocks localhost may miss)")
    ap.add_argument("--allow-private", action="store_true", help="Allow auditing localhost or private dev URLs")
    ap.add_argument("--json", action="store_true", help="Print full JSON report to stdout")
    args = ap.parse_args()

    try:
        report = run_readiness_audit(
            args.url,
            allow_private=args.allow_private,
            external_crosscheck=args.external_crosscheck,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    ws = ensure_workspace(args.workspace)
    out_path = ws / "readiness.json"
    write_json(out_path, report)

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"AI Readiness Audit: {report['domain']} ({report['target_url']})")
        print(f"Score: {report['score']}/100 | Stage {report['stage']}/4: {report['stage_name']}")
        print(f"Summary: {report['stage_summary']}\n")
        print("Live AI Bot Probes:")
        for p in report["agent_probes"]:
            mark = "OK" if (p["reachable"] and p["robots_allowed"]) else "BLOCKED"
            print(f"  [{mark:7}] {p['agent']:18} HTTP={p['http_status']} | robots={'allow' if p['robots_allowed'] else 'DISALLOW'} | {p['detail']}")
        print("\nPrioritized Fixes:")
        if not report["top_fixes"]:
            print("  None — all core checks passed!")
        for i, fx in enumerate(report["top_fixes"], 1):
            print(f"  {i}. [{fx['impact'].upper()}] {fx['title']} ({fx['stage']}): {fx['detail']}")
            print(f"     Fix: {fx['action']}")
        print(f"\nSaved full report -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
