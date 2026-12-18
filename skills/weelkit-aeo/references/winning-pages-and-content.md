# Writing Pages AI Engines Actually Cite (Not Drop)

One of the clearest patterns from inspecting raw ChatGPT, Perplexity, and Google AI retrieval logs is the **Retrieved-but-Dropped** gap: your page *does* get fetched by the AI's web search, but when the model synthesizes its answer, it drops your page and cites a competitor, a Reddit thread, or a review directory instead.

Why does that happen? Because marketing pages are usually written to *persuade* with slogans, while AI answer engines select pages that *resolve a buyer's question cleanly with verifiable facts*.

## Why Pages Get Dropped (Even When They Rank on Google)

1. **Vague openings:** Three paragraphs of "In today's fast-evolving landscape..." before stating what the product does, who it is for, or how much it costs.
2. **Missing numbers and constraints:** Saying "flexible enterprise-grade pricing" instead of "$29/month for up to 5 seats; free plan includes 1 project".
3. **Self-serving hype instead of honest trade-offs:** Self-ranked *"Top 10 Best Tools in 2026 (#1 Our Product!)"* blog posts are increasingly ignored or discounted by modern LLMs and readers alike.
4. **No extractable structure:** Prose walls with zero HTML `<table>` comparisons, zero question-matched headings, and zero visible update dates.
5. **Client-side hidden details:** Pricing toggles, FAQ answers, or specs loaded only after clicking a JS tab.

---

## The Five Highest-ROI Page Types to Build or Upgrade First

### 1. Transparent Pricing & Limits Page (`/pricing`)
Pricing hallucinations are the #1 factual bug across AI engines. Fix them permanently:
- Render every plan name, exact price (monthly and annual), included limits, free-tier limits, and overage rules in plain server-rendered HTML (both cards AND a clean HTML `<table>` comparing plans).
- Add a concise 40–60 word plain-text summary right above or below the table: *"ExampleBrand offers a Free tier (1 project, 5 prompts), Starter at $49/month (50 prompts, 3 seats), and Growth at $149/month (200 prompts, 10 seats)."*
- Include a short FAQ answering real billing objections (free trial, cancellation, annual discount, self-hosting vs cloud).
- Add a visible `Last updated` `<time datetime="YYYY-MM-DD">` so AI engines prefer your official page over a 2-year-old G2 comment.

### 2. Honest Comparison & Alternatives Pages (`/compare/brand-vs-competitor`, `/alternatives/competitor`)
Do NOT write hit pieces or fake "10 green checkmarks for us, 10 red Xs for them" tables. AI engines cross-check claims against third-party sources and reward balanced, specific comparisons:
- **Opening verdict (first 80 words):** State clearly who should choose Competitor X (e.g., *"Choose Competitor X if you need legacy Salesforce enterprise workflows and have a $25k/year budget"*) and who should choose Your Brand (*"Choose Your Brand if you want self-hostable Docker deployment and transparent $29/mo pricing"*).
- **Factual HTML `<table>`:** Compare concrete, verifiable dimensions — pricing model, hosting/deployment, setup time, integrations, core limits, ideal team size. Every competitor fact must be verified from their live public docs/pricing page (date-stamped!).
- **Honest "Where Competitor X Wins" section:** Naming 2–3 real strengths of the competitor dramatically increases credibility with both buyers and AI synthesis models.
- **Real switching / migration path:** Concrete steps or time required to move over.

### 3. Direct Buyer-Question & Use-Case Answer Pages
Use the exact **hidden fan-out queries** from `aeo/data/retrieval.json` and real buyer threads from `aeo/prompts.json` to pick topics buyers actually ask AI:
- Structure each major H2 as a concrete question or decision criterion.
- Follow every H2 immediately with a **40–70 word direct answer paragraph** that could be quoted standalone without losing context.
- Back every claim with specific numbers, architecture details, code snippets, benchmarks, or real customer constraints.

### 4. Clear "What Is [Brand]?" / Product Overview & Entity Home (`/`, `/product`, `/about`)
Especially critical when `entity_check.py` flags low brand recognition or a **name collision**:
- First sentence of the homepage and `/about`: `[Brand] is a [exact category] for [exact audience] that [concrete core capability].`
- State your company/legal name, domain, founder/team, open-source repo (if applicable), and what you are *not* (if people confuse you with another brand of the same name).
- Keep this description word-for-word consistent across `<title>`, `<meta name="description">`, `/llms.txt`, `Organization` JSON-LD, GitHub README, LinkedIn, and review directories.

### 5. Documentation & Integration Guides (`/docs/...`)
For developer tools and B2B SaaS, **docs pages are cited far more often than blog posts**:
- Give every major integration its own clean, server-rendered page (e.g., `/docs/integrations/astro`, `/docs/integrations/nextjs`, `/docs/self-hosting/docker`).
- Include working, minimal copy-paste examples, exact version requirements, and real error troubleshooting.

---

## How to Run a Winning-Page Upgrade in the User's Repo

1. Run `scripts/page_compare.py <your-url> <winner-1> <winner-2> --workspace aeo`.
2. Inspect `structural_gaps` in the output: SSR word count, HTML `<table>` presence, explicit pricing/numbers, question-led H2s, `<time datetime>` freshness, and JSON-LD parity.
3. Inspect the user's actual codebase first to match their framework, component library, typography, and design tokens — never bolt on ugly mismatched blocks or robotic AI prose.
4. Edit the page cleanly, run their build/typecheck (`npm run build`, etc.) to confirm zero regressions, and record the edit date so you can re-audit visibility 2–4 weeks later.

## Writing Style Standard (Zero AI Slop)
- Write plain, direct, human prose.
- Avoid filler intros ("In today's rapidly changing world..."), repetitive bold-lead bullet spam, em-dash overuse, and vague superlatives ("revolutionary", "seamless", "best-in-class").
- Every sentence should carry a concrete fact, constraint, example, or decision rule.
