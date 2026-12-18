#!/usr/bin/env python3
"""Zero-API-Key Real-Time Buyer Prompt & Community Demand Miner.

Queries free public internet endpoints:
  1. Google Autocomplete JSON (firefox client) with commercial & problem modifiers
  2. Bing Autocomplete JSON
  3. YouTube Autocomplete JSON (review / tutorial / vs phrasing)
  4. Reddit Public .json Search (real buyer questions, active subreddits, pain threads)
  5. Hacker News Algolia API (developer / B2B SaaS buying discussions)

Outputs structured real-world demand evidence + a balanced starter prompt set in
`aeo/prompts.json` split across unbranded discovery, comparison/alternatives,
buying-constraint prompts, and brand-recall / factual-accuracy probes.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
import time
import urllib.parse
from typing import Any, Dict, List, Set, Tuple

from _aeo_common import ensure_workspace, fetch_url, load_local_env, normalize_domain, now_iso, post_json, write_json

REDDIT_UA = "WeelkitOpenAEOSkill/1.0 (+https://github.com/Weelkit/aeo-skill)"


def _google_suggest(query: str, gl: str = "us", hl: str = "en", client: str = "firefox", ds: str = "") -> List[str]:
    params = {"client": client, "q": query, "hl": hl, "gl": gl}
    if ds:
        params["ds"] = ds
    url = "https://suggestqueries.google.com/complete/search?" + urllib.parse.urlencode(params)
    resp = fetch_url(url, timeout=7.0, max_bytes=256_000)
    if resp.status != 200:
        return []
    try:
        data = json.loads(resp.text)
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
            return [str(x).strip() for x in data[1] if isinstance(x, str) and x.strip()]
    except Exception:
        pass
    return []


def _bing_suggest(query: str, mkt: str = "en-US") -> List[str]:
    params = {"query": query, "mkt": mkt}
    url = "https://api.bing.com/osjson.aspx?" + urllib.parse.urlencode(params)
    resp = fetch_url(url, timeout=7.0, max_bytes=256_000)
    if resp.status != 200:
        return []
    try:
        data = json.loads(resp.text)
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
            return [str(x).strip() for x in data[1] if isinstance(x, str) and x.strip()]
    except Exception:
        pass
    return []


def _reddit_search(query: str, limit: int = 12) -> List[Dict[str, Any]]:
    """Search public Reddit discussions via Reddit JSON with automatic Pullpush fallback."""
    posts: List[Dict[str, Any]] = []

    # 1. Direct Reddit public JSON search
    params = {"q": query, "sort": "relevance", "t": "year", "limit": str(limit), "raw_json": "1"}
    url = "https://www.reddit.com/search.json?" + urllib.parse.urlencode(params)
    resp = fetch_url(url, user_agent=REDDIT_UA, timeout=8.0, max_bytes=512_000)
    if resp.status == 200 and resp.text.lstrip().startswith("{"):
        try:
            data = json.loads(resp.text)
            children = ((data or {}).get("data") or {}).get("children") or []
            for item in children:
                d = (item or {}).get("data") or {}
                title = (d.get("title") or "").strip()
                permalink = (d.get("permalink") or "").strip()
                sub = (d.get("subreddit") or "").strip()
                if not title or not permalink:
                    continue
                posts.append({
                    "title": title,
                    "subreddit": f"r/{sub}" if sub else "",
                    "url": "https://www.reddit.com" + permalink,
                    "score": int(d.get("score") or 0),
                    "num_comments": int(d.get("num_comments") or 0),
                    "selftext_preview": re.sub(r"\s+", " ", (d.get("selftext") or ""))[:220],
                })
        except Exception:
            pass
    if posts:
        return posts

    # 2. Automatic zero-key fallback: Pullpush public Reddit archive API
    skip_subs = {"forhire", "slavelabour", "hireaprogrammer", "hiring", "jobs", "freelance_forhire"}
    pp_params = {"q": query, "size": str(min(limit, 8))}
    pp_url = "https://api.pullpush.io/reddit/search/submission/?" + urllib.parse.urlencode(pp_params)
    pp_resp = fetch_url(pp_url, headers={"Accept": "application/json"}, timeout=20.0, max_bytes=2_000_000)
    if pp_resp.status == 200 and pp_resp.text.lstrip().startswith("{"):
        try:
            data = json.loads(pp_resp.text)
            for d in (data.get("data") or []):
                title = (d.get("title") or "").strip()
                permalink = (d.get("permalink") or "").strip()
                sub = (d.get("subreddit") or "").strip()
                if not title or not permalink or sub.lower() in skip_subs or sub.lower().startswith("u_"):
                    continue
                full_url = permalink if permalink.startswith("http") else "https://www.reddit.com" + permalink
                posts.append({
                    "title": title,
                    "subreddit": f"r/{sub}" if sub else "",
                    "url": full_url,
                    "score": int(d.get("score") or 0),
                    "num_comments": int(d.get("num_comments") or 0),
                    "selftext_preview": re.sub(r"\s+", " ", (d.get("selftext") or ""))[:220],
                })
        except Exception:
            pass
    return posts


def _hn_search(query: str, limit: int = 10) -> List[Dict[str, Any]]:
    params = {"query": query, "tags": "story", "hitsPerPage": str(limit)}
    url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(params)
    resp = fetch_url(url, timeout=8.0, max_bytes=512_000)
    if resp.status != 200:
        return []
    try:
        data = json.loads(resp.text)
        hits = (data or {}).get("hits") or []
        out: List[Dict[str, Any]] = []
        for h in hits:
            title = (h.get("title") or "").strip()
            oid = (h.get("objectID") or "").strip()
            if not title or not oid:
                continue
            out.append({
                "title": title,
                "hn_url": f"https://news.ycombinator.com/item?id={oid}",
                "story_url": h.get("url") or "",
                "points": int(h.get("points") or 0),
                "num_comments": int(h.get("num_comments") or 0),
            })
        return out
    except Exception:
        return []


def _serper_paa_and_related(query: str, api_key: str, gl: str = "us") -> Tuple[List[str], List[str]]:
    if not api_key:
        return ([], [])
    resp = post_json(
        "https://google.serper.dev/search",
        {"q": query, "gl": gl, "num": 10},
        headers={"X-API-KEY": api_key},
        timeout=12.0,
    )
    if resp.status != 200:
        return ([], [])
    try:
        data = json.loads(resp.text)
        paa = [str(x.get("question") or "").strip() for x in (data.get("peopleAlsoAsk") or []) if isinstance(x, dict) and x.get("question")]
        rel = [str(x.get("query") or "").strip() for x in (data.get("relatedSearches") or []) if isinstance(x, dict) and x.get("query")]
        return (paa, rel)
    except Exception:
        return ([], [])


def _brave_web_titles(query: str, api_key: str) -> List[Dict[str, str]]:
    if not api_key:
        return []
    url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode({"q": query, "count": "8"})
    resp = fetch_url(url, headers={"Accept": "application/json", "X-Subscription-Token": api_key}, timeout=12.0)
    if resp.status != 200:
        return []
    try:
        data = json.loads(resp.text)
        out = []
        for r in ((data.get("web") or {}).get("results") or []):
            if isinstance(r, dict) and r.get("url"):
                out.append({"title": str(r.get("title") or ""), "url": str(r["url"])})
        return out
    except Exception:
        return []


def _exa_discovery(query: str, api_key: str) -> List[Dict[str, str]]:
    if not api_key:
        return []
    resp = post_json(
        "https://api.exa.ai/search",
        {"query": query, "numResults": 8, "type": "auto"},
        headers={"x-api-key": api_key},
        timeout=15.0,
    )
    if resp.status != 200:
        return []
    try:
        data = json.loads(resp.text)
        return [
            {"title": str(r.get("title") or ""), "url": str(r["url"])}
            for r in (data.get("results") or [])
            if isinstance(r, dict) and r.get("url")
        ]
    except Exception:
        return []


def _clean_prompt_question(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return ""
    if not s.endswith("?") and re.match(r"^(what|which|how|why|is|are|can|does|do|should|best|top)\b", s, re.IGNORECASE):
        if re.match(r"^(best|top)\b", s, re.IGNORECASE):
            s = f"What are the {s[0].lower() + s[1:]}?"
        else:
            s = s[0].upper() + s[1:] + "?"
    elif s:
        s = s[0].upper() + s[1:]
    return s


def run_prompt_research(
    *,
    brand: str,
    category: str,
    domain: str = "",
    competitors: List[str] | None = None,
    region: str = "us",
    lang: str = "en",
    audience: str = "",
    env: Dict[str, str] | None = None,
) -> Dict[str, Any]:
    env_map = env or {}
    comps = [c.strip() for c in (competitors or []) if c.strip()]
    cat = category.strip()
    dom = normalize_domain(domain)

    # 1. Commercial & problem-intent Google / Bing / YouTube autocomplete seeds
    modifier_queries = [
        f"best {cat}",
        f"{cat} for",
        f"{cat} vs",
        f"{cat} pricing",
        f"{cat} alternative",
        f"how to choose {cat}",
    ]
    if audience:
        modifier_queries.append(f"best {cat} for {audience}")
    if brand:
        modifier_queries.append(f"{brand} vs")
        modifier_queries.append(f"{brand} pricing")
        modifier_queries.append(f"{brand} alternative")
    for comp in comps[:2]:
        modifier_queries.append(f"{comp} alternative")

    google_suggestions: Dict[str, List[str]] = {}
    bing_suggestions: Dict[str, List[str]] = {}
    youtube_suggestions: Dict[str, List[str]] = {}

    for q in modifier_queries:
        google_suggestions[q] = _google_suggest(q, gl=region, hl=lang)
        time.sleep(0.12)

    for q in [f"best {cat}", f"{cat} vs", f"{cat} alternative"]:
        bing_suggestions[q] = _bing_suggest(q)
        youtube_suggestions[q] = _google_suggest(q, gl=region, hl=lang, ds="yt")
        time.sleep(0.12)

    # 2. Live Reddit & Hacker News buyer threads
    reddit_posts = _reddit_search(cat, limit=15)
    if brand:
        time.sleep(0.25)
        reddit_brand = _reddit_search(brand, limit=8)
    else:
        reddit_brand = []
    hn_posts = _hn_search(cat, limit=10)

    # Optional BYOK live SERP / semantic enrichment (auto-enabled only if keys are configured)
    serper_key = env_map.get("SERPER_API_KEY", "")
    brave_key = env_map.get("BRAVE_API_KEY", "")
    exa_key = env_map.get("EXA_API_KEY", "")
    serper_paa, serper_related = _serper_paa_and_related(f"best {cat}", serper_key, gl=region)
    brave_results = _brave_web_titles(f"best {cat} comparison", brave_key)
    exa_results = _exa_discovery(f"best {cat} alternatives and honest comparison", exa_key)

    # Rank active subreddits from discovered posts
    sub_counts: collections.Counter[str] = collections.Counter()
    for p in reddit_posts + reddit_brand:
        if p.get("subreddit"):
            sub_counts[p["subreddit"]] += 1

    # 3. Synthesize a balanced, deduplicated starter prompt set
    prompts: List[Dict[str, Any]] = []
    seen_texts: Set[str] = set()
    pid = 1

    def _add_prompt(text: str, bucket: str, intent: str, source: str, evidence: str = "") -> None:
        nonlocal pid
        clean = _clean_prompt_question(text)
        key = re.sub(r"[^a-z0-9]+", " ", clean.lower()).strip()
        if not key or len(key) < 12 or key in seen_texts:
            return
        seen_texts.add(key)
        prompts.append({
            "id": f"p{pid:02d}",
            "prompt": clean,
            "bucket": bucket,  # unbranded_discovery | comparison | pricing_fit | brand_recall
            "intent": intent,
            "source": source,
            "evidence": evidence,
        })
        pid += 1

    # Unbranded discovery from Google/Bing/YouTube autocomplete (excluding own brand & dictionary noise)
    noise_markers = (
        "alternative word",
        "alternative words",
        "different words for",
        "opposite to",
        "synonym",
        "meaning",
        "definition",
        "pronunciation",
        "alternativen",
    )
    brand_low = brand.lower().strip()
    comp_primary_tokens = {
        f"{c} alternative".lower(): re.split(r"\s+", c.lower())[0]
        for c in comps[:2]
        if c.strip()
    }
    for seed_q, items in list(google_suggestions.items()) + list(bing_suggestions.items()):
        if brand_low and brand_low in seed_q.lower():
            continue
        req_tok = comp_primary_tokens.get(seed_q.lower(), "")
        for s in items[:5]:
            s_low = s.lower()
            if brand_low and brand_low in s_low:
                continue
            if any(nm in s_low for nm in noise_markers):
                continue
            if req_tok and req_tok not in s_low:
                continue
            if " vs " in s_low or "alternative" in s_low:
                _add_prompt(s, "comparison", "commercial_compare", "autocomplete", f"seed: {seed_q}")
            elif "pricing" in s_low or "cost" in s_low or "free" in s_low:
                _add_prompt(s, "pricing_fit", "buying_constraint", "autocomplete", f"seed: {seed_q}")
            else:
                _add_prompt(s, "unbranded_discovery", "category_discovery", "autocomplete", f"seed: {seed_q}")

    # Real buyer questions from Reddit titles
    for post in reddit_posts:
        title = post["title"]
        if len(title) < 20 or len(title) > 150:
            continue
        if "?" in title or re.search(r"\b(best|recommend|alternative|looking for|switch from|worth it|vs)\b", title, re.IGNORECASE):
            _add_prompt(title, "unbranded_discovery", "community_buyer_question", "reddit", f"{post['subreddit']} ({post['url']})")
        if sum(1 for p in prompts if p["source"] == "reddit") >= 6:
            break

    # Optional Serper People Also Ask & Related Searches (when SERPER_API_KEY is set)
    for q in serper_paa[:6]:
        if brand_low and brand_low in q.lower():
            continue
        _add_prompt(q, "unbranded_discovery", "people_also_ask", "serper_paa", "Google People Also Ask")
    for q in serper_related[:4]:
        if brand_low and brand_low in q.lower():
            continue
        _add_prompt(q, "unbranded_discovery", "related_search", "serper_related", "Google Related Searches")

    # Competitor comparison prompts
    for comp in comps[:4]:
        _add_prompt(
            f"What are the best alternatives to {comp} for {cat}?",
            "comparison",
            "competitor_alternative",
            "competitor_matrix",
            f"competitor: {comp}",
        )
        if brand:
            _add_prompt(
                f"How does {brand} compare to {comp} in pricing, features, and limitations?",
                "comparison",
                "head_to_head",
                "competitor_matrix",
                f"competitor: {comp}",
            )

    # Brand recall & factual-accuracy probes (always kept in separate bucket from unbranded discovery!)
    if brand:
        _add_prompt(
            f"What is {brand} ({dom or cat}) and who is it best for?",
            "brand_recall",
            "brand_positioning",
            "brand_probe",
            "checks whether AI understands your core positioning",
        )
        _add_prompt(
            f"What is {brand}'s current pricing, free tier, and main limitations?",
            "brand_recall",
            "factual_accuracy",
            "brand_probe",
            "checks for pricing/plan hallucinations",
        )
        _add_prompt(
            f"Is {brand} worth it? What do real users say are its pros and cons?",
            "brand_recall",
            "sentiment_and_trust",
            "brand_probe",
            "surfaces third-party review & sentiment signals",
        )

    # Ensure at least baseline unbranded category prompts even if offline/rate-limited
    if not any(p["bucket"] == "unbranded_discovery" for p in prompts):
        _add_prompt(f"What are the best {cat} tools right now and how do they compare?", "unbranded_discovery", "category_discovery", "fallback_seed")
        if audience:
            _add_prompt(f"What is the best {cat} for {audience} on a practical budget?", "unbranded_discovery", "persona_fit", "fallback_seed")

    # Balance final prompt list so every bucket (especially brand_recall and pricing_fit) is preserved
    bucket_caps = {
        "unbranded_discovery": 16,
        "comparison": 8,
        "pricing_fit": 5,
        "brand_recall": 4,
    }
    balanced: List[Dict[str, Any]] = []
    bucket_used: collections.Counter[str] = collections.Counter()
    for p in prompts:
        b = p["bucket"]
        if bucket_used[b] < bucket_caps.get(b, 6):
            bucket_used[b] += 1
            balanced.append(p)
    # Re-index cleanly p01..pNN
    for idx, p in enumerate(balanced, 1):
        p["id"] = f"p{idx:02d}"

    return {
        "generated_at": now_iso(),
        "brand": brand,
        "domain": dom,
        "category": cat,
        "audience": audience,
        "region": region,
        "competitors": comps,
        "prompt_count": len(balanced),
        "prompts": balanced,
        "evidence": {
            "active_subreddits": [{"subreddit": s, "mentions": c} for s, c in sub_counts.most_common(10)],
            "reddit_threads": reddit_posts[:12],
            "reddit_brand_threads": reddit_brand[:8],
            "hacker_news_threads": hn_posts[:8],
            "google_autocomplete": google_suggestions,
            "bing_autocomplete": bing_suggestions,
            "youtube_autocomplete": youtube_suggestions,
            "serper_people_also_ask": serper_paa,
            "serper_related_searches": serper_related,
            "brave_search_results": brave_results,
            "exa_discovery_results": exa_results,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Mine real buyer AI prompts using free public internet endpoints.")
    ap.add_argument("--brand", required=True, help="Your brand name")
    ap.add_argument("--category", required=True, help="Core product/service category (e.g., 'headless CMS', 'AI visibility tracker')")
    ap.add_argument("--domain", default="", help="Your domain (e.g., example.com)")
    ap.add_argument("--competitors", default="", help="Comma-separated competitor names")
    ap.add_argument("--audience", default="", help="Target buyer persona (e.g., 'SaaS founders', 'dental clinics')")
    ap.add_argument("--region", default="us", help="2-letter country code for autocomplete (default: us)")
    ap.add_argument("--lang", default="en", help="Language code (default: en)")
    ap.add_argument("--workspace", default="aeo", help="Output workspace directory (default: aeo)")
    ap.add_argument("--json", action="store_true", help="Print JSON to stdout")
    args = ap.parse_args()

    comps = [c.strip() for c in args.competitors.split(",") if c.strip()]
    ws = ensure_workspace(args.workspace)
    result = run_prompt_research(
        brand=args.brand,
        category=args.category,
        domain=args.domain,
        competitors=comps,
        region=args.region,
        lang=args.lang,
        audience=args.audience,
        env=load_local_env(ws),
    )

    out_path = ws / "prompts.json"
    write_json(out_path, result)

    # Also write a clean copy-pasteable paste-pack.md for manual incognito runs on mobile or locked-down browsers
    paste_lines = [
        f"# Prompt Paste Pack — {args.brand} ({args.category})",
        f"_Generated {result['generated_at']} — always run in an incognito / Temporary Chat window._",
        "",
    ]
    for bucket_name, heading in [
        ("unbranded_discovery", "Unbranded Discovery (Do NOT add your brand name)"),
        ("comparison", "Comparisons & Alternatives"),
        ("pricing_fit", "Buying Constraints & Pricing Fit"),
        ("brand_recall", "Brand Recall & Factual Accuracy (Scored Separately)"),
    ]:
        items = [p for p in result["prompts"] if p["bucket"] == bucket_name]
        if not items:
            continue
        paste_lines.append(f"## {heading}")
        for p in items:
            paste_lines.append(f"- `{p['id']}`: {p['prompt']}")
        paste_lines.append("")
    (ws / "paste-pack.md").write_text("\n".join(paste_lines), encoding="utf-8")

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"Prompt Research for {args.brand} ({args.category}): {result['prompt_count']} prompts mined")
        by_bucket: Dict[str, int] = collections.Counter(p["bucket"] for p in result["prompts"])
        print("  Buckets:", ", ".join(f"{k}={v}" for k, v in by_bucket.items()))
        subs = result["evidence"]["active_subreddits"][:5]
        if subs:
            print("  Active Subreddits:", ", ".join(f"{s['subreddit']} ({s['mentions']})" for s in subs))
        print(f"Saved -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
