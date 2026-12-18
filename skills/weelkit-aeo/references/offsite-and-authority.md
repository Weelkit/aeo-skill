# Off-Site Citations, Community Channels & Entity Corroboration

You can have a 100/100 technical readiness score and spotless pricing pages and still barely appear in unbranded ChatGPT, Perplexity, or Google AI answers. Why?

Because AI search engines cross-verify vendor claims against **independent third-party sources** — especially Reddit discussions, YouTube walkthroughs, review directories (G2, Capterra, Software Advice, GetApp, AlternativeTo, TrustRadius), GitHub repositories, LinkedIn posts, and independent editorial comparisons.

When you run `scripts/offsite_intel.py --workspace aeo`, you stop guessing which communities matter and get the **exact URLs AI engines already cite** for your buyer prompts, flagged with whether your brand is missing there.

---

## 1. Exact Cited Reddit Threads & Subreddits (`aeo/offsite/reddit-targets.md`)

Reddit is one of the highest-weight third-party sources across Google AI Overviews, Perplexity, and ChatGPT Search for software, consumer, and B2B buying questions.

How to work from `aeo/offsite/reddit-targets.md` effectively (without getting banned or hurting your reputation):
1. **Start with open, cited threads where `brand_gap = brand_missing`.** Check whether the thread is still open for comments or archived.
2. **Use a transparent personal or branded founder/engineer account.** Always disclose affiliation in one plain sentence (*"Full disclosure: I build ExampleBrand, so take this with a grain of salt..."*). Redditors respect honesty and immediately flag stealth astroturfing.
3. **Answer the person's exact constraints first.** Mention when a competitor is a better fit, explain concrete trade-offs, and share specific technical or pricing details. Never drop a naked marketing link.
4. **If a cited thread is archived**, note its subreddit (`r/...`) and the exact recurring question buyers ask there — participate authentically in newer active threads in that same subreddit, and answer that exact question cleanly on your own docs/comparison page.

## 2. Review Directories, Backlink Building & High-Authority Hubs

For SaaS, AI tools, B2B software, and agencies, high-authority directories (G2, Capterra, GetApp, Software Advice, TrustRadius, AlternativeTo, Product Hunt, Crunchbase, Clutch, SaaSHub, SourceForge, and niche AI/developer directories) build both **domain authority (backlinks)** and **third-party AI citation corroboration**.

Run the built-in open-source directory matcher to build a category-matched shortlist from **1,750+ curated directories** (`volodstaimi/Startup-Launch-List`, MIT, cached locally):

```bash
python3 "$SKILL_SCRIPTS/directory_matcher.py" --workspace aeo --min-dr 40 --limit 40
# Or strictly dofollow free directories:
python3 "$SKILL_SCRIPTS/directory_matcher.py" --workspace aeo --min-dr 50 --dofollow-only --pricing free
```

How `directory_matcher.py` prioritizes targets intelligently:
- Auto-matches the right categories (`AI Directory`, `Review Directory`, `Software Directory`, `Startup Directory`, `SaaS Marketplace`, `Design Directory`, `API Marketplace`, `Community`) from `aeo/site-profile.json`.
- **AI-Citation Priority Boost:** Any directory domain already observed in `aeo/data/citations.json` jumps straight to the top as `[AI CITED]`.
- **Automatic Deduplication:** If DataForSEO backlinks were run (`aeo/data/backlinks.json`), directories you already have a backlink from are skipped automatically.
- **Grounded Submission Kit:** Outputs `aeo/offsite/backlink-directories.md` with your verified brand name, canonical URL, category, one-liner, and pricing so every external profile matches your website word-for-word.

Quality rules (avoid wasting time on spam):
- **Work top-down by AI-cited + DR 50+ first.** Ten listings on respected review/software hubs beat 200 low-DR auto-generated spam directories.
- **Skip reciprocal-badge traps** on low-DR sites that demand a sitewide footer link back to them just to list you.
- **Fix stale existing listings:** Stale G2 or Crunchbase pricing is one of the most common sources of AI pricing hallucinations.
- **Collect authentic customer reviews naturally:** A handful of detailed, specific customer reviews naming real use cases and workflows outweighs generic 5-word praise because AI extractors quote concrete pros/cons verbatim.

## 3. YouTube Walkthroughs & Honest Comparisons

YouTube transcripts are indexed heavily by Google AI Overviews, Gemini, and Perplexity — especially for *"X vs Y"*, *"X review"*, and *"how to set up X"* queries.
- Check `aeo/offsite/directory-targets.md` for cited YouTube videos where your product is missing.
- Publish concise, zero-fluff 3–8 minute product walkthroughs and honest comparison demos on your own channel (with clean chapters, accurate captions/transcripts, and exact product terminology in the title and description).
- Reach out politely to independent creators whose cited videos cover your exact category when you have a genuinely relevant release or integration to test.

## 4. LinkedIn Posts, Newsletters & Independent Editorial Listicles

- **Independent roundups & comparison blogs (`brand_missing`):** Look for editorial articles cited 2+ times across your prompts. Send a short, factual, low-friction note to the author with:
  - One sentence on what your product does and who it is for
  - Current verified pricing and differentiator
  - A live demo/docs link (no pressure, no canned PR pitch)
- **LinkedIn:** Founder/engineering posts that share original benchmarks, real technical teardowns, or transparent category comparisons often get indexed directly by Perplexity and Google AI.

## 5. Entity Grounding & Knowledge Graph Consistency (`entity_check.py`)

AI engines resolve entities more reliably when every public profile agrees on who you are:
- Maintain identical **Brand Name, Canonical URL, Category Phrase, and 1-Sentence Description** across:
  - Your website homepage (`<title>`, H1, `Organization` JSON-LD `sameAs`)
  - `/llms.txt`
  - GitHub organization & repo descriptions
  - LinkedIn company page
  - Crunchbase, G2, Capterra, Product Hunt, AlternativeTo
- Only create or edit a Wikidata/Wikipedia entry if your company genuinely meets Wikipedia/Wikidata notability guidelines — never spam encyclopedic sites or create conflict-of-interest promotional stubs. Instead, link existing verified public profiles inside `Organization.sameAs`.
