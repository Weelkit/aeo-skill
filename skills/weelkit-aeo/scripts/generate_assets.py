#!/usr/bin/env python3
"""Grounded AEO Asset Generator (llms.txt, robots.txt AI snippet, JSON-LD).

Builds ready-to-review starter files strictly from verified data already inside
`aeo/site-profile.json`, `aeo/readiness.json`, `aeo/site-graph.json`, and
`aeo/entity.json` — never fabricates prices, awards, or fake ratings.
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List

from _aeo_common import ensure_workspace, normalize_domain, now_iso, read_json, write_json


def _bucket_pages(pages: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "core": [],
        "docs": [],
        "comparisons": [],
        "guides": [],
        "other": [],
    }
    for p in pages:
        if not p.get("is_html") or (p.get("status") or 0) >= 400:
            continue
        u = p.get("url") or ""
        path = (urllib.parse.urlparse(u).path or "/").lower()
        if path in ("/", "/pricing", "/plans", "/product", "/features", "/about", "/contact"):
            buckets["core"].append(p)
        elif any(k in path for k in ("/docs", "/documentation", "/api", "/reference", "/changelog")):
            buckets["docs"].append(p)
        elif any(k in path for k in ("/compare", "-vs-", "/vs/", "alternative")):
            buckets["comparisons"].append(p)
        elif any(k in path for k in ("/blog", "/guide", "/learn", "/resources", "/tools")):
            buckets["guides"].append(p)
        else:
            buckets["other"].append(p)
    return buckets


def generate_assets(workspace_dir: str | Path, *, allow_training_bots: bool = True) -> Dict[str, Any]:
    ws = ensure_workspace(workspace_dir)
    out_dir = ws / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)

    profile = read_json(ws / "site-profile.json", {}) or {}
    readiness = read_json(ws / "readiness.json", {}) or {}
    site_graph = read_json(ws / "site-graph.json", {}) or {}
    entity = read_json(ws / "entity.json", {}) or {}

    meta = readiness.get("meta") or {}
    domain = normalize_domain(profile.get("domain") or readiness.get("domain") or "")
    origin = f"https://{domain}" if domain else (readiness.get("target_url") or "https://example.com").rstrip("/")
    brand = profile.get("brand") or meta.get("title") or domain or "Your Brand"
    summary = (
        profile.get("summary")
        or meta.get("meta_description")
        or f"Official website and documentation for {brand}."
    )
    pages = site_graph.get("pages") or []
    buckets = _bucket_pages(pages)

    # 1. Generate /llms.txt following concise llmstxt.org conventions
    llms_lines = [
        f"# {brand}",
        "",
        f"> {summary}",
        "",
    ]
    if profile.get("facts"):
        llms_lines.append("## Key Facts")
        for fact in profile["facts"]:
            llms_lines.append(f"- {fact}")
        llms_lines.append("")

    def _append_section(heading: str, items: List[Dict[str, Any]], cap: int = 12) -> None:
        if not items:
            return
        llms_lines.append(f"## {heading}")
        for p in items[:cap]:
            t = (p.get("title") or p["url"]).strip()
            desc = (p.get("meta_description") or "").strip()
            suffix = f": {desc}" if desc else ""
            llms_lines.append(f"- [{t}]({p['url']}){suffix}")
        llms_lines.append("")

    if pages:
        _append_section("Core Pages", buckets["core"])
        _append_section("Documentation & Reference", buckets["docs"])
        _append_section("Comparisons & Alternatives", buckets["comparisons"])
        _append_section("Guides & Free Tools", buckets["guides"])
    else:
        llms_lines += [
            "## Core Pages",
            f"- [Home]({origin}/): {summary}",
            "",
        ]

    llms_path = out_dir / "llms.txt"
    llms_path.write_text("\n".join(llms_lines).strip() + "\n", encoding="utf-8")

    # 2. Generate robots.txt AI-crawler snippet (cleanly separating search bots from training bots)
    robots_lines = [
        "# AI Search & Live Retrieval Crawlers (Allow so AI engines can read & cite your pages)",
        "User-agent: OAI-SearchBot",
        "Allow: /",
        "",
        "User-agent: ChatGPT-User",
        "Allow: /",
        "",
        "User-agent: Claude-SearchBot",
        "Allow: /",
        "",
        "User-agent: ClaudeBot",
        "Allow: /",
        "",
        "User-agent: PerplexityBot",
        "Allow: /",
        "",
        "# Model Training Crawlers (" + ("Allowed" if allow_training_bots else "Opted out while keeping search citations active") + ")",
        "User-agent: GPTBot",
        "Allow: /" if allow_training_bots else "Disallow: /",
        "",
        "User-agent: Google-Extended",
        "Allow: /" if allow_training_bots else "Disallow: /",
        "",
        "User-agent: CCBot",
        "Allow: /" if allow_training_bots else "Disallow: /",
        "",
        "User-agent: *",
        "Allow: /",
        "",
        f"Sitemap: {origin}/sitemap.xml",
        "",
    ]
    robots_path = out_dir / "robots-ai-snippet.txt"
    robots_path.write_text("\n".join(robots_lines), encoding="utf-8")

    # 3. Generate validated JSON-LD templates grounded in real profile + entity sameAs
    same_as = list(dict.fromkeys(
        (profile.get("same_as") or [])
        + (entity.get("recommended_same_as_candidates") or [])
    ))

    org_schema: Dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": brand,
        "url": origin,
        "description": summary,
    }
    if same_as:
        org_schema["sameAs"] = same_as

    website_schema: Dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": brand,
        "url": origin,
    }

    product_schema: Dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": profile.get("schema_type") or "SoftwareApplication",
        "name": brand,
        "url": origin,
        "applicationCategory": profile.get("category") or "BusinessApplication",
        "description": summary,
    }
    if profile.get("starting_price") is not None:
        product_schema["offers"] = {
            "@type": "Offer",
            "price": str(profile["starting_price"]),
            "priceCurrency": profile.get("currency") or "USD",
        }

    jsonld_bundle = {
        "generated_at": now_iso(),
        "note": "Review every field against your live visible page copy before deploying. Never include claims, prices, or ratings that do not appear visibly on the page.",
        "organization": org_schema,
        "website": website_schema,
        "product": product_schema,
    }
    jsonld_path = out_dir / "json-ld-templates.json"
    write_json(jsonld_path, jsonld_bundle)

    return {
        "generated_at": now_iso(),
        "files": [str(llms_path), str(robots_path), str(jsonld_path)],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate grounded starter llms.txt, robots.txt AI rules, and JSON-LD.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--disallow-training", action="store_true", help="Disallow model-training bots (GPTBot, Google-Extended, CCBot) while allowing live AI search bots")
    ap.add_argument("--json", action="store_true", help="Print JSON summary")
    args = ap.parse_args()

    res = generate_assets(args.workspace, allow_training_bots=not args.disallow_training)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print("Generated grounded AEO starter assets:")
        for f in res["files"]:
            print(f"  -> {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
