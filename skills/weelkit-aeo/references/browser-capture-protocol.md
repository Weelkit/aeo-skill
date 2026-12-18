# Local Incognito Browser Capture Protocol

When you check how AI answer engines talk about a brand, **how** you query them determines whether your data is real or fake. Checking ChatGPT or Google while signed into your own founder account produces artificially flattering answers because search history, prior chats, saved memory, and cookies nudge the model toward your brand.

This guide explains how to capture clean, reproducible AI answers, exact citation links, and hidden web-retrieval JSON locally on the user's machine.

## Non-Negotiable Rules

1. **Always use an incognito / ephemeral browser context.** Zero shared cookies, zero logged-in chat history, zero personalization. Open a fresh context before starting a capture batch (or per engine).
2. **Keep the browser visible.** Run headful so the user sees what is happening and can intervene cleanly if needed.
3. **Never bypass login walls or human verification.** If ChatGPT, Google, Perplexity, or Cloudflare presents a CAPTCHA, Turnstile challenge, cookie consent wall, or sign-in modal, **stop and ask the user** to complete it directly in the open browser window. Never write workarounds, solver scripts, or stealth evasion hacks.
4. **Pace politely.** Wait 3–6 seconds between prompts and run prompts one at a time. Local captures are meant for focused 5–25 prompt audits, not bulk scraping.
5. **Save every captured run into `aeo/data/runs.jsonl`** via `scripts/record_run.py` so the data immediately powers `citations.csv`, `offsite/`, `gaps.json`, and `aeo/report.html`.

---

## Mode 1: Using Your Agent's Built-In Browser Tool (Zero Extra Install)

If you have access to a browser tool (Playwright MCP, Chrome DevTools MCP, Antigravity Browser, Cursor Browser, Claude-in-Chrome, etc.), follow this exact sequence for each prompt in `aeo/prompts.json`:

### 1. Perplexity (`https://www.perplexity.ai/`)
- Open a fresh incognito tab/context at `https://www.perplexity.ai/`.
- Wait for the main prompt box to load. If a sign-in or verification dialog blocks the box, pause and ask the user to dismiss/complete it.
- Type the exact prompt verbatim (do not paraphrase or inject the brand name into an unbranded prompt) and submit.
- Wait until streaming finishes and the **Sources** strip appears above or beside the answer.
- Click the **Sources** tab/button if truncated so all cited URLs are visible in the DOM.
- Extract:
  - The complete visible answer text.
  - Every cited URL (`href`) and its anchor/card title (excluding `perplexity.ai` navigation links).
  - Any visible "Searched for..." query pills (log these as `--fanout`).

### 2. ChatGPT Web (`https://chatgpt.com/?temporary-chat=true`)
- Open `https://chatgpt.com/?temporary-chat=true` in a fresh incognito context (Temporary Chat disables saved memory and chat history even if the user signs in).
- Submit the prompt verbatim. If web search does not trigger automatically on a commercial/factual prompt, enable the **Search** toggle if available (note in `capture_mode` whether search was active).
- Wait for the full answer to stop streaming.
- Click the **Sources** pill at the bottom of the answer to open the Sources sidebar.
- Extract:
  - The complete answer text.
  - Every external URL + title listed in the Sources sidebar (strip `utm_source=chatgpt.com` automatically via `record_run.py`).
- **Bonus Deep Capture (Fan-Out Queries & Dropped Pages):**
  If the user is signed into a normal ChatGPT tab (or you have Chrome DevTools Network access on their machine), grab the raw retrieval JSON:
  1. Look at the URL after the answer finishes: `https://chatgpt.com/c/<conversation-id>`.
  2. Open DevTools → **Network** tab, filter by `<conversation-id>` (or `backend-api/conversation`), and reload once.
  3. Save the JSON response body into `aeo/raw/chatgpt-<prompt-id>.json`.
  4. Run `python3 "$SKILL_SCRIPTS/analyze_retrieval.py" aeo/raw/ --workspace aeo`.
  That single file reveals the **exact fan-out queries ChatGPT ran**, **every URL it retrieved**, and **which pages (including your own!) it retrieved and then dropped before writing the answer**.

### 3. Google Search (AI Overviews & AI Mode)
- Open `https://www.google.com/search?hl=en&gl=us&q=<url-encoded-prompt>` in a fresh incognito window (adjust `gl=` to match the user's target market, e.g., `gb`, `ca`, `au`, `de`).
- If Google shows a consent dialog or "unusual traffic" check, pause and let the user handle it directly.
- Look for the **AI Overview** block at the top of the SERP. If it has a **Show more** button, click it to expand the full AI answer and right-hand citation cards.
- Note explicitly if **no AI Overview appeared** for that query (that is useful signal too — Google does not trigger AI Overviews on every query!).
- Extract the AI Overview text (or clearly label `engine="google_organic"` if only organic results showed) and every cited card URL (unwrapping any `/url?q=...` wrapper).

### 4. Bing Copilot Search (`https://www.bing.com/search?q=...`)
- Open `https://www.bing.com/search?q=<url-encoded-prompt>` in incognito.
- Wait for the Copilot Answer / AI Summary block (if triggered) and expand **Sources / Learn more**.
- Extract the answer text and all outgoing cited URLs.

### 5. Gemini & Claude (When User Signs In Locally)
- Gemini Web (`https://gemini.google.com/`) and Claude (`https://claude.ai/`) typically require the user's own session.
- If the user wants those included, ask them to open a clean session (no project instructions or custom memory mentioning their brand), run the prompts, and either let you read the rendered page or save the text + cited links into `aeo/raw/`.

---

## Saving Captured Runs Cleanly

After each prompt (or in a batch at the end of an engine sweep), ingest directly into `aeo/data/` so all CSVs, visibility scores, off-site lists, and `report.html` update automatically.

### Single Run Command
```bash
python3 "$SKILL_SCRIPTS/record_run.py" \
  --workspace aeo \
  --prompt-id p01 \
  --bucket unbranded_discovery \
  --engine perplexity \
  --prompt "What are the best open-source headless CMS options for Astro?" \
  --answer-file aeo/raw/p01-perplexity.txt \
  --cite "https://www.reddit.com/r/astro/comments/..." \
  --cite "https://docs.example.com/astro-guide" \
  --fanout "best open source headless cms astro 2026"
```

### Batch Ingestion (Recommended for 5+ Prompts)
Write a JSON array to `aeo/raw/batch-<date>.json`:
```json
[
  {
    "prompt_id": "p01",
    "bucket": "unbranded_discovery",
    "engine": "perplexity",
    "prompt": "What are the best open-source headless CMS options for Astro?",
    "answer_text": "...",
    "cited_urls": [
      {"url": "https://www.reddit.com/r/astro/comments/...", "title": "Best CMS for Astro?"}
    ],
    "fanout_queries": ["best open source headless cms astro"],
    "factual_issues": []
  }
]
```
Then run:
```bash
python3 "$SKILL_SCRIPTS/record_run.py" --workspace aeo --from-json aeo/raw/batch-2026-12-18.json
```

---

## Mode 2: Local Playwright CLI Helper (`scripts/browser_capture.py`)

If the user does not have an agent browser tool enabled and wants a single local script to launch a visible incognito Chromium window:

```bash
# One-time optional setup on the user's computer:
pip install playwright && python3 -m playwright install chromium

# Run 8 prompts across Perplexity and Google in fresh incognito contexts:
python3 "$SKILL_SCRIPTS/browser_capture.py" --workspace aeo --engines perplexity,google --limit 8

# Or test ChatGPT Web (also passively captures /backend-api/conversation JSON into aeo/raw/):
python3 "$SKILL_SCRIPTS/browser_capture.py" --workspace aeo --engines chatgpt --limit 5
```

Because AI UIs evolve frequently, if any selector changes on a live engine, fall back smoothly to Mode 1 (interactive agent browser) or manual paste into `record_run.py`.
