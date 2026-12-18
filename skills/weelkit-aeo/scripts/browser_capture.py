#!/usr/bin/env python3
"""Optional Local Incognito Browser Automation Runner (Mode 2, Playwright).

Launches a fresh, ephemeral incognito browser context on the user's own computer
(no cookies, no personal chat history, no login bias), searches prompts from
`aeo/prompts.json` sequentially across supported AI search surfaces:
  - perplexity  (https://www.perplexity.ai/)
  - chatgpt     (https://chatgpt.com/)
  - google      (https://www.google.com/search?q=...)
  - bing        (https://www.bing.com/search?q=...)

Safety & Transparency:
  - Runs in a visible browser window by default so the user sees every step.
  - NEVER attempts to bypass CAPTCHAs, anti-bot gates, or login walls. If a
    surface asks for sign-in or human verification, the script pauses cleanly
    and lets the user complete it directly in the visible window (or skip).
  - Extracts the rendered answer text, expands/collects all outgoing citation
    URLs, optionally captures passive network retrieval JSON into `aeo/raw/`,
    and feeds everything into `record_run.py` so `aeo/data/` updates live.

Note: Requires optional `playwright` (`pip install playwright && playwright install chromium`).
If your coding agent already has browser tools (Playwright MCP, Chrome DevTools MCP,
Antigravity/Cursor/Claude browser), you can use Mode 1 (`references/browser-capture-protocol.md`)
with zero extra installation!
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from _aeo_common import (
    canonicalize_url,
    ensure_workspace,
    normalize_domain,
    now_iso,
    read_json,
    write_json,
)
from record_run import build_run_record, rebuild_aggregates
from _aeo_common import append_jsonl

ENGINE_OWN_DOMAINS = {
    "perplexity": {"perplexity.ai", "pplx.ai"},
    "chatgpt": {"chatgpt.com", "openai.com", "oaistatic.com", "oaiusercontent.com"},
    "google": {"google.com", "gstatic.com", "googleusercontent.com", "googleapis.com", "youtube.com"},
    "bing": {"bing.com", "microsoft.com", "msn.com", "live.com"},
}

VERIFICATION_MARKERS = (
    "verify you are human",
    "unusual traffic",
    "i'm not a robot",
    "complete the security check",
    "confirm you are human",
    "just a moment",
)


def _needs_human_attention(page_text: str, page_url: str) -> bool:
    low = (page_text or "")[:6000].lower()
    if any(m in low for m in VERIFICATION_MARKERS):
        return True
    if any(tok in (page_url or "").lower() for tok in ("/sorry/", "challenge", "captcha")):
        return True
    return False


def _prompt_human_pause(engine: str, reason: str, interactive: bool) -> bool:
    """Pause cleanly for the user in the visible browser window. Returns True to continue, False to skip."""
    if not interactive or not sys.stdin.isatty():
        print(f"  [PAUSE/SKIP] {engine}: {reason} (non-interactive mode; skipping cleanly).", file=sys.stderr)
        return False
    print(f"\n  [ACTION NEEDED] {engine}: {reason}")
    print("  Complete it directly in the open browser window, then press Enter to continue (or type 'skip' + Enter): ", end="", flush=True)
    ans = sys.stdin.readline().strip().lower()
    return ans != "skip"


def _extract_external_links(page: Any, engine: str, keep_youtube: bool = True) -> List[Dict[str, str]]:
    """Collect visible external citation links from the rendered page."""
    skip_domains = set(ENGINE_OWN_DOMAINS.get(engine, set()))
    if keep_youtube and "youtube.com" in skip_domains:
        skip_domains.discard("youtube.com")

    js = """
    () => {
      const anchors = Array.from(document.querySelectorAll('a[href^="http"]'));
      const out = [];
      for (const a of anchors) {
        const rect = a.getBoundingClientRect();
        if (rect.width === 0 && rect.height === 0) continue;
        const href = a.href || '';
        const text = (a.innerText || a.getAttribute('aria-label') || a.title || '').trim();
        out.push({ url: href, title: text.slice(0, 180) });
      }
      return out;
    }
    """
    try:
        raw_links = page.evaluate(js) or []
    except Exception:
        return []

    seen = set()
    cleaned: List[Dict[str, str]] = []
    for item in raw_links:
        u = str(item.get("url") or "").strip()
        if not u.startswith(("http://", "https://")):
            continue
        # Unwrap Google /url?q=... redirects if present
        parsed = urllib.parse.urlparse(u)
        if "google." in (parsed.hostname or "") and parsed.path == "/url":
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("q"):
                u = qs["q"][0]
        dom = normalize_domain(u)
        if not dom or any(dom == sd or dom.endswith("." + sd) for sd in skip_domains):
            continue
        c = canonicalize_url(u)
        if c and c not in seen:
            seen.add(c)
            cleaned.append({"url": c, "title": str(item.get("title") or "").strip()})
    return cleaned[:40]


def _capture_google(page: Any, prompt: str, interactive: bool) -> Tuple[str, List[Dict[str, str]], bool]:
    q_url = "https://www.google.com/search?hl=en&gl=us&q=" + urllib.parse.quote_plus(prompt)
    page.goto(q_url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3000)

    body_text = page.inner_text("body")
    if _needs_human_attention(body_text, page.url):
        if not _prompt_human_pause("google", "Google requested human verification or consent", interactive):
            return ("", [], False)
        page.wait_for_timeout(1500)
        body_text = page.inner_text("body")

    # Try to expand AI Overview ("Show more") if present
    for label in ("Show more", "See more"):
        try:
            btn = page.get_by_role("button", name=label).first
            if btn.is_visible(timeout=800):
                btn.click(timeout=1500)
                page.wait_for_timeout(800)
        except Exception:
            pass

    # Extract main search column text
    try:
        answer = page.locator("#center_col, #rcnt, main").first.inner_text(timeout=4000)
    except Exception:
        answer = page.inner_text("body")
    links = _extract_external_links(page, "google")
    return (answer.strip(), links, True)


def _capture_bing(page: Any, prompt: str, interactive: bool) -> Tuple[str, List[Dict[str, str]], bool]:
    q_url = "https://www.bing.com/search?q=" + urllib.parse.quote_plus(prompt)
    page.goto(q_url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3000)

    body_text = page.inner_text("body")
    if _needs_human_attention(body_text, page.url):
        if not _prompt_human_pause("bing", "Bing requested verification or consent", interactive):
            return ("", [], False)
        page.wait_for_timeout(1500)

    try:
        answer = page.locator("#b_results, main").first.inner_text(timeout=4000)
    except Exception:
        answer = page.inner_text("body")
    links = _extract_external_links(page, "bing")
    return (answer.strip(), links, True)


def _capture_perplexity(page: Any, prompt: str, interactive: bool) -> Tuple[str, List[Dict[str, str]], bool]:
    page.goto("https://www.perplexity.ai/", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(2500)

    body_text = page.inner_text("body")
    if _needs_human_attention(body_text, page.url):
        if not _prompt_human_pause("perplexity", "Perplexity requested verification or sign-in", interactive):
            return ("", [], False)
        page.wait_for_timeout(1500)

    # Find prompt input box
    box = None
    for sel in ("textarea[placeholder]", "div[contenteditable='true']", "textarea"):
        loc = page.locator(sel).first
        try:
            if loc.is_visible(timeout=2500):
                box = loc
                break
        except Exception:
            continue
    if box is None:
        if not _prompt_human_pause("perplexity", "Could not locate prompt input automatically", interactive):
            return ("", [], False)
        box = page.locator("textarea, div[contenteditable='true']").first

    box.click()
    box.fill(prompt)
    page.keyboard.press("Enter")
    page.wait_for_timeout(12000)

    try:
        answer = page.locator("main").first.inner_text(timeout=5000)
    except Exception:
        answer = page.inner_text("body")
    links = _extract_external_links(page, "perplexity")
    return (answer.strip(), links, True)


def _capture_chatgpt(page: Any, prompt: str, interactive: bool, raw_dir: Path, prompt_id: str) -> Tuple[str, List[Dict[str, str]], bool]:
    captured_payloads: List[Dict[str, Any]] = []

    def _on_response(resp: Any) -> None:
        try:
            if "/backend-api/conversation/" in resp.url and resp.status == 200:
                ct = (resp.headers.get("content-type") or "").lower()
                if "application/json" in ct:
                    captured_payloads.append(resp.json())
        except Exception:
            pass

    page.on("response", _on_response)
    try:
        page.goto("https://chatgpt.com/?temporary-chat=true", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(3000)

        body_text = page.inner_text("body")
        if _needs_human_attention(body_text, page.url):
            if not _prompt_human_pause("chatgpt", "ChatGPT requested verification or sign-in", interactive):
                return ("", [], False)
            page.wait_for_timeout(1500)

        box = None
        for sel in ("#prompt-textarea", "div[contenteditable='true']", "textarea"):
            loc = page.locator(sel).first
            try:
                if loc.is_visible(timeout=3000):
                    box = loc
                    break
            except Exception:
                continue
        if box is None:
            if not _prompt_human_pause("chatgpt", "Please dismiss any modal or sign in so the prompt box is visible", interactive):
                return ("", [], False)
            box = page.locator("#prompt-textarea, div[contenteditable='true'], textarea").first

        box.click()
        box.fill(prompt)
        page.keyboard.press("Enter")
        # Wait for web-grounded response to finish rendering
        page.wait_for_timeout(16000)

        # Try clicking "Sources" button if present to reveal all citation links
        try:
            src_btn = page.get_by_role("button", name=re.compile(r"sources?", re.IGNORECASE)).first
            if src_btn.is_visible(timeout=1500):
                src_btn.click(timeout=2000)
                page.wait_for_timeout(1200)
        except Exception:
            pass

        try:
            articles = page.locator("article")
            cnt = articles.count()
            answer = articles.nth(cnt - 1).inner_text(timeout=4000) if cnt > 0 else page.locator("main").first.inner_text(timeout=4000)
        except Exception:
            answer = page.inner_text("body")

        links = _extract_external_links(page, "chatgpt")
        if captured_payloads:
            write_json(raw_dir / f"chatgpt-{prompt_id or 'run'}-{int(time.time())}.json", captured_payloads[-1])
        return (answer.strip(), links, True)
    finally:
        try:
            page.remove_listener("response", _on_response)
        except Exception:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description="Run polite local incognito browser captures via Playwright.")
    ap.add_argument("--workspace", default="aeo", help="Workspace directory (default: aeo)")
    ap.add_argument("--engines", default="perplexity,google", help="Comma-separated engines: perplexity,chatgpt,google,bing")
    ap.add_argument("--limit", type=int, default=5, help="Max prompts to capture from aeo/prompts.json (default: 5)")
    ap.add_argument("--prompt", default="", help="Run a single ad-hoc prompt instead of reading aeo/prompts.json")
    ap.add_argument("--delay", type=float, default=3.0, help="Polite pause in seconds between prompts (default: 3.0)")
    ap.add_argument("--headless", action="store_true", help="Run headless (not recommended; visible headful mode lets you handle login/verification)")
    ap.add_argument("--non-interactive", action="store_true", help="Skip prompts requiring human verification instead of pausing")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "Playwright is not installed.\n"
            "You have two easy options:\n"
            "  1. Zero-install Mode 1: Ask your coding agent to use its built-in browser tool following `references/browser-capture-protocol.md`.\n"
            "  2. Local CLI Mode 2: Install Playwright once:\n"
            "       pip install playwright && python3 -m playwright install chromium\n",
            file=sys.stderr,
        )
        return 2

    ws = ensure_workspace(args.workspace)
    profile = read_json(ws / "site-profile.json", {}) or {}
    prompts_doc = read_json(ws / "prompts.json", {}) or {}

    brand = profile.get("brand") or prompts_doc.get("brand") or ""
    domain = profile.get("domain") or prompts_doc.get("domain") or ""
    aliases = profile.get("aliases") or []
    not_confused = profile.get("not_confused_with") or []
    competitors = profile.get("competitors") or prompts_doc.get("competitors") or []

    if args.prompt.strip():
        prompt_items = [{"id": "adhoc01", "prompt": args.prompt.strip(), "bucket": "unbranded_discovery"}]
    else:
        prompt_items = (prompts_doc.get("prompts") or [])[: max(1, args.limit)]

    if not prompt_items:
        print("ERROR: No prompts found. Run scripts/prompt_research.py first or pass --prompt '...'", file=sys.stderr)
        return 1

    engines = [e.strip().lower() for e in args.engines.split(",") if e.strip()]
    supported = {"perplexity", "chatgpt", "google", "bing"}
    engines = [e for e in engines if e in supported]
    if not engines:
        print(f"ERROR: Choose from supported engines: {', '.join(sorted(supported))}", file=sys.stderr)
        return 1

    interactive = not args.non_interactive
    captured_count = 0

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=args.headless)
        try:
            for item in prompt_items:
                pid = item.get("id") or ""
                ptext = item.get("prompt") or ""
                bucket = item.get("bucket") or "unbranded_discovery"
                if not ptext:
                    continue

                for eng in engines:
                    print(f"[{eng}] Capturing ({pid}): {ptext}")
                    # Fresh ephemeral incognito context per engine run -> zero cookie/history bias
                    context = browser.new_context(
                        viewport={"width": 1366, "height": 900},
                        locale="en-US",
                    )
                    page = context.new_page()
                    try:
                        if eng == "google":
                            ans, links, ok = _capture_google(page, ptext, interactive)
                        elif eng == "bing":
                            ans, links, ok = _capture_bing(page, ptext, interactive)
                        elif eng == "perplexity":
                            ans, links, ok = _capture_perplexity(page, ptext, interactive)
                        elif eng == "chatgpt":
                            ans, links, ok = _capture_chatgpt(page, ptext, interactive, ws / "raw", pid)
                        else:
                            ok, ans, links = False, "", []

                        if ok and ans:
                            rec = build_run_record(
                                prompt=ptext,
                                prompt_id=pid,
                                bucket=bucket,
                                engine=eng,
                                answer_text=ans,
                                brand=brand,
                                domain=domain,
                                aliases=aliases,
                                competitors=competitors,
                                not_confused_with=not_confused,
                                cited_urls=links,
                                capture_mode="playwright_incognito",
                                incognito=True,
                            )
                            append_jsonl(ws / "data" / "runs.jsonl", rec)
                            captured_count += 1
                            print(
                                f"  -> Saved | mentioned={rec['brand_mentioned']} cited={rec['brand_cited']} "
                                f"links={len(rec['cited_urls'])}"
                            )
                        else:
                            print(f"  -> Skipped (no answer captured)")
                    except Exception as exc:
                        print(f"  -> Error capturing {eng}: {exc}", file=sys.stderr)
                    finally:
                        context.close()

                    if args.delay > 0:
                        time.sleep(args.delay)
        finally:
            browser.close()

    if captured_count > 0:
        rebuild_aggregates(ws)
    print(f"\nDone. Captured {captured_count} incognito run(s) into {ws / 'data' / 'runs.jsonl'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
