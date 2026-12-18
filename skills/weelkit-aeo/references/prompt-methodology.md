# Buyer Prompt Research Methodology

Most AEO audits fail at step one because the prompt list is garbage. If you only ask *"What is [Brand]?"* or *"Best [hyper-specific tagline copied from your hero section]?"*, you manufacture a flattering score that has zero connection to how buyers actually discover vendors.

Real buyers do not type your positioning copy into ChatGPT or Perplexity. They describe a **situation, constraint, budget, stack, or alternative they are trying to leave**.

## The Four Prompt Buckets (Keep Them Separate!)

A strong local audit uses **15 to 25 prompts** split across four distinct buckets in `aeo/prompts.json`:

### 1. Unbranded Discovery (`unbranded_discovery`) — 50–60% of the set
Prompts where the buyer has **never heard of you**. Never include your brand name here.
- Bad (too broad / SEO keyword): `"CRM software"` or `"best headless CMS"`
- Good (real multi-constraint buyer prompt):
  - `"What is the best self-hosted headless CMS that works cleanly with Astro and has a visual editor for non-technical writers?"`
  - `"Looking for an affordable SOC 2 compliance platform for a 15-person B2B SaaS startup on AWS — what are the realistic options under $10k/year?"`
  - `"Which emergency dentist in Austin takes Delta Dental and has weekend appointments?"`

Notice the pattern: **category + concrete stack/persona/budget/geo constraint**. Those are the prompts where smaller, well-positioned brands actually win recommendations even against billion-dollar incumbents.

### 2. Comparisons & Alternatives (`comparison`) — 20–25% of the set
Buyers who already know the category leader and are shortlisting:
- `"What are the best alternatives to [Incumbent] for [key pain point like high pricing / slow setup / vendor lock-in]?"`
- `"[Brand] vs [Competitor]: honest differences in pricing, limits, and who each one is best for"`

### 3. Buying Constraints & Implementation Fit (`pricing_fit`) — 10–15% of the set
Bottom-of-funnel questions right before signup or purchase:
- `"How much does [category] actually cost for a small team of 5?"`
- `"Does [category] require engineering time to maintain, or can marketers run it?"`

### 4. Brand Recall & Factual Accuracy (`brand_recall`) — 3–4 prompts, ALWAYS scored separately
These test **accuracy and reputation**, NOT discovery:
- `"What is [Brand] ([domain]) and who is it best for?"`
- `"What is [Brand]'s current pricing, free tier, and main limitations?"`
- `"Is [Brand] legitimate / worth it? What are the main pros and cons mentioned by users?"`

Never average `brand_recall` into `unbranded_discovery`. `record_run.py` automatically separates them so you always see true unbranded discovery honestly.

---

## Mining Real Buyer Language (Zero Paid Tools)

Run `scripts/prompt_research.py` first. It pulls live signals from five free public sources:
1. **Google Autocomplete** (`best X`, `X vs`, `X alternative`, `X pricing`, `X for ...`) — shows what people actually type right now.
2. **Bing & YouTube Autocomplete** — catches comparison/review phrasing (`X review`, `X vs Y`, `is X worth it`).
3. **Reddit public `.json` threads** — the goldmine for real multi-constraint phrasing! Buyers on Reddit explain *why* they hate an incumbent and *what constraints* matter. Convert messy thread titles into natural prompts.
4. **Hacker News Algolia API** — sharp developer & B2B SaaS skepticism, trade-offs, and self-hosted vs. managed questions.

After running `prompt_research.py`, **always curate the raw list by hand**:
- Delete repetitive near-duplicates.
- Rewrite keyword fragments (`"headless cms pricing"`) into full natural questions buyers actually ask an AI assistant.
- Remove prompts irrelevant to the user's real ICP (e.g., enterprise RFP prompts for a $29/mo indie product, or hobbyist prompts for an enterprise security vendor).

---

## Edge Cases You Must Handle Deliberately

### Brand Name Collisions
If `entity_check.py` flags `name_collision_risk: true` (for example, a product named "Pulse", "Nova", "Atlas", or "Prism"), test **both**:
1. Bare brand name (`"What is Atlas pricing?"`) — reveals whether AI confuses you with another company.
2. Disambiguated brand (`"What is Atlas (atlas.example.com), the deployment platform?"`) — reveals what AI knows once disambiguated.
If bare queries collide, prioritize entity disambiguation (`<title>`, H1, `/llms.txt`, `Organization` JSON-LD `description` + `sameAs`, and consistent category pairing across external profiles).

### Local & Regional Businesses
Always include the city/neighborhood/region inside discovery prompts (`"best commercial HVAC repair in Dallas"`), set `--region` in `prompt_research.py`, and pass matching `gl=` on Google Search captures.

### Developer Tools & Open Source
Include stack-specific and architecture-constraint prompts (`"TypeScript SDK"`, `"Docker self-hostable"`, `"Postgres"`, `"MIT license"`, `"MCP support"`). Developers frequently ask AI *"Compare X vs Y for Next.js App Router"* or *"What open-source tool solves Z?"*.

### Regulated Categories (Health, Finance, Legal)
AI engines apply heavier trust and source-authority thresholds in YMYL categories. Include prompts checking credentials, compliance claims, and citation sources — and verify that pages expose clear author credentials, methodology, dates, and primary references.
