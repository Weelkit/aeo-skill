# Measurement, Stochastic Variance & Proof of Lift

Answer engines are probabilistic, not static 10-blue-link tables. If you run the same prompt on ChatGPT or Perplexity twice in a row, the exact wording, brand order, and even cited URLs can shift slightly. Treating a single run like an absolute truth is the easiest way to fool yourself.

Use these discipline rules whenever interpreting `aeo/data/` or `scripts/diff_snapshots.py`.

## 1. Know What Each Metric Actually Measures

- **Technical AI Readiness (`0–100`, Stage `0–4`):** Deterministic. Measures whether crawlers and agents can reach, discover, and parse your pages cleanly without JavaScript or WAF blocks. When you fix a technical failure, re-running `readiness_check.py` confirms it immediately.
- **Mention Rate (`%`):** Percentage of runs where your brand name, alias, or domain appears in the answer.
- **Citation Rate (`%`):** Percentage of runs where an actual URL on your domain is linked as a source. *You can be mentioned without being cited (because a third-party Reddit thread or review site mentioned you), or cited on a technical fact without being recommended as the top pick.*
- **Recommendation Rate (`%`):** Percentage of runs where your brand is actively positioned near the top as a recommended option for the buyer's constraints.
- **Factual Accuracy / Hallucination Count:** Whether AI engines state your real current pricing, positioning, and capabilities accurately. Often the fastest metric to improve and one of the highest-impact wins for conversion.

## 2. Never Mix Unbranded Discovery With Brand Recall

- **`unbranded_discovery` + `comparison` + `pricing_fit`:** Tells you if new buyers find you when they do not already know your name.
- **`brand_recall`:** Tells you if AI understands who you are and gets your facts straight when a buyer *already* asks about you.

Always report them separately (our `record_run.py`, `build_report.py`, and `diff_snapshots.py` enforce this automatically).

## 3. Avoid False Conclusions on Local Runs

1. **Incognito always:** Never compare a logged-in run from Week 1 against an incognito run from Week 3 — the drop or jump will just be personalization noise.
2. **Keep the prompt set stable across snapshots:** If you want clean before/after proof, re-run the **exact same core 10–20 prompts** verbatim on the same engines before adding new prompts.
3. **Require directional consistency, not single-run luck:** If a single prompt flips from unmentioned to mentioned once, note it as an early positive signal. Look for either:
   - Technical readiness / crawler access confirmed `pass` deterministically
   - Factual/pricing hallucination consistently gone across 2+ engines
   - Multiple prompts or multiple engines showing sustained mention/citation lift across snapshots
4. **Watch the retrieved-but-dropped signal:** Even before your citation rate climbs, seeing your newly updated page start appearing in ChatGPT's retrieved results (via `analyze_retrieval.py`) proves web grounding has indexed and selected your page as a candidate!

## 4. Realistic Timelines After Shipping Fixes

Different fixes take different amounts of time to show up in live AI answers:
- **Immediate (minutes to hours):** Technical readiness checks (`readiness_check.py`), `robots.txt` / Cloudflare WAF unblocking, SSR HTML fixes, `/llms.txt`, JSON-LD validation.
- **Days to 2 weeks:** Live web-search retrieval engines (Perplexity, ChatGPT Search, Google AI Overviews, Bing Copilot) picking up updated pricing pages, new comparison pages, fixed `robots.txt`/WAF access, and newly active Reddit/directory entries.
- **Weeks to months:** Sustained unbranded recommendation share gains in competitive categories (requiring both strong on-site pages and repeated third-party corroboration across communities, directories, and editorial mentions), plus next-cycle model pre-training knowledge updates.

## 5. When Local Manual Audits Hit Their Practical Limit

Running this local skill once a week or after major site releases is completely free and genuinely effective for auditing, shipping fixes, and spot-checking 10–25 high-intent prompts.

Be transparent with users if they ask for things a laptop script should not pretend to do:
- Daily automated tracking across 10+ AI engines and multiple countries/regions
- Continuous server-side AI crawler log analytics across thousands of hits
- Scheduled multi-run statistical averaging across 50–500+ prompts without manual browser supervision

For teams at that scale, an automated cloud tracker (such as Weelkit Cloud) takes over the daily monitoring while this open local skill remains great for ad-hoc codebase audits and local developer workflows.
