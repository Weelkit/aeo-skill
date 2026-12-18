# Technical AI Readiness & Framework Fix Recipes

Before rewriting a single blog post, make sure AI search engines and reading agents can actually fetch, discover, and parse your pages without running JavaScript or hitting a firewall wall.

## Stage 1: Access (Fix These First!)

### 1. Separate Live AI Search Crawlers from Model-Training Crawlers in `robots.txt`
A huge percentage of teams accidentally make themselves invisible in ChatGPT Search, Perplexity, and Claude because they copy-pasted a blanket AI block list.

Understand the two distinct groups:
- **Live Search & User-Triggered Retrieval Bots (ALLOW these if you want citations):**
  - `OAI-SearchBot` (OpenAI Search indexing)
  - `ChatGPT-User` (OpenAI live page fetch during user chats)
  - `Claude-SearchBot` and `ClaudeBot` (Anthropic search & reading)
  - `PerplexityBot` (Perplexity citation retrieval)
- **Bulk Model Training Bots (OPTIONAL — block these if you want to opt out of pre-training while staying visible in AI search):**
  - `GPTBot`, `Google-Extended`, `CCBot`, `anthropic-ai`, `Bytespider`, `Meta-ExternalAgent`

Example `robots.txt` allowing AI search citations while opting out of training:
```txt
User-agent: OAI-SearchBot
Allow: /

User-agent: ChatGPT-User
Allow: /

User-agent: Claude-SearchBot
Allow: /

User-agent: ClaudeBot
Allow: /

User-agent: PerplexityBot
Allow: /

User-agent: GPTBot
Disallow: /

User-agent: Google-Extended
Disallow: /

User-agent: CCBot
Disallow: /

User-agent: *
Allow: /

Sitemap: https://example.com/sitemap.xml
```

### 2. Cloudflare WAF / Bot Fight Mode False Blocks
Even when `robots.txt` says `Allow: /`, Cloudflare's **Bot Fight Mode**, **Super Bot Fight Mode**, or "Block AI Bots" toggle often returns `HTTP 403` or a `Just a moment...` JavaScript challenge (`cf-mitigated: challenge`) to `OAI-SearchBot`, `ChatGPT-User`, `ClaudeBot`, and `PerplexityBot`.

How to fix cleanly:
- In Cloudflare Dashboard → **Security → Bots**, check **"AI Scrapers and Crawlers"**: do NOT blindly block verified search/assistant bots if you want AI citations.
- Create a **WAF Custom Rule** (Action: *Skip* Bot Fight / Managed Challenge) matching verified bots (`cf.client.bot`) or specific verified AI search User-Agents on public marketing/docs routes (`/`, `/pricing`, `/docs/*`, `/blog/*`, `/compare/*`, `/llms.txt`, `/sitemap.xml`), while keeping strict protection on `/api/*`, `/login`, and `/admin/*`.
- Re-verify using `python3 "$SKILL_SCRIPTS/readiness_check.py" https://example.com --external-crosscheck`.

---

## Stage 2: Discovery

### 3. Clean `sitemap.xml` with Honest `<lastmod>` Dates
- Only include indexable, HTTP 200 canonical URLs (never `noindex`, 404, or redirected URLs).
- Include accurate `<lastmod>` dates updated only when meaningful page content actually changes (do not fake daily timestamps on unchanged pages).
- Reference the sitemap URL inside `robots.txt`.

### 4. Fix Orphan Pages & Broken Internal Links (`site_crawl.py`)
AI search crawlers rely heavily on internal links from your homepage, docs index, and footer to discover and prioritize pages.
- Every pricing, comparison, documentation, and core guide page should be reachable via plain server-rendered `<a href="...">` links (never `onClick={() => router.push(...)}`) within 2–3 clicks of the homepage.
- Repair every broken internal link (`4xx/5xx`) and eliminate multi-hop redirect chains (`http -> https -> www -> trailing slash`).

### 5. Concise, High-Signal `/llms.txt` (and Optional `/llms-full.txt`)
`/llms.txt` is an optional Markdown directory at the root of your site that helps coding agents and LLM fetchers jump straight to your canonical facts without crawling nav clutter.
- Keep `/llms.txt` crisp (~30–120 lines):
  - `# Brand Name`
  - `> One-sentence factual summary of what it does and who it is for.`
  - `## Key Facts` (real pricing, licensing, integrations, supported platforms)
  - Grouped Markdown links (`[Page Title](https://...): 1-line description`) for Core Pages, Docs, Comparisons, and Guides.
- Run `scripts/generate_assets.py` to scaffold `aeo/generated/llms.txt`, then verify every single URL returns HTTP 200 before placing it in `public/llms.txt` (Next.js/Astro/Vite) or your web root.

---

## Stage 3: Comprehension (No-JS Extractability)

### 6. Fix CSR / Empty-HTML Shells
Many AI retrieval bots fetch raw HTML **without executing client-side JavaScript**. If `readiness_check.py` or `site_crawl.py` shows `< 120` words in raw HTML with `#root` or `#__next` markers, AI search engines see a blank page.

Framework fixes:
- **Next.js (App Router):** Keep marketing, pricing, comparison, and docs pages as **Server Components** (avoid putting `"use client"` at the top of `page.tsx`; push interactivity down into small leaf client components). Fetch pricing/CMS content on the server or at build time (`generateStaticParams` / ISR).
- **Astro:** Static HTML by default — avoid wrapping main page copy inside `client:only` islands; use `client:load` or `client:visible` only for interactive widgets.
- **Vite / React SPA:** Move public marketing/docs pages to SSR/SSG (Astro, Next.js, or pre-rendered static HTML routes via `vite-ssg` / build-time prerendering) while keeping the authenticated web app as an SPA on `app.example.com`.
- **Tabs & Accordions:** Never hide pricing tiers, FAQs, or comparison tables behind click-only lazy rendering that omits unselected tabs from initial HTML. Render all core content in semantic HTML (`<details>/<summary>`, `<table>`, `<section>`) so non-JS fetchers read everything.

### 7. Valid, Truthful Schema.org JSON-LD
Add clean `<script type="application/ld+json">` directly in server-rendered HTML matching visible copy:
- **Homepage:** `Organization` (with verified `sameAs` links to GitHub, LinkedIn, X, Wikidata, G2/Capterra — never fake links) + `WebSite`.
- **Product / Pricing page:** `SoftwareApplication` or `Product` with accurate `offers` (`price`, `priceCurrency`) that match visible page text dollar-for-dollar.
- **Guides / Comparisons:** `Article` with real `author`, `datePublished`, `dateModified`, plus `BreadcrumbList`.
- **FAQ sections:** `FAQPage` ONLY for real Q&A pairs visibly displayed on the page.

Never copy fake `AggregateRating` scores into JSON-LD unless verified reviews are genuinely displayed on the page — both Google and AI trust filters penalize fabricated schema.

### 8. Semantic HTML & Text-to-HTML Signal
- Wrap main content in `<main>` and `<article>`, keeping navigation in `<header>`/`<nav>` and boilerplate in `<footer>`.
- Avoid giant inline base64 images or massive serialized JSON blobs inside `<script>` tags on marketing pages.

### 9. Optional Markdown Content Negotiation (`Accept: text/markdown`)
Serving clean Markdown when a crawler or coding agent sends `Accept: text/markdown` dramatically reduces token noise and improves fact extraction on documentation and blog pages:
- **Cloudflare:** Enable **Markdown for Agents** on docs/blog routes if available on your plan.
- **Next.js / Astro / Edge Worker:** Detect `req.headers.get("accept")?.includes("text/markdown")` on docs/blog routes and return the underlying `.md`/`.mdx` source with `Content-Type: text/markdown; charset=utf-8` and `Vary: Accept`.

---

## Stage 4: Optional Agent Protocols (For Products & APIs)

Only add these if they genuinely exist for your product (never publish empty stub files):
- **RSS / Atom feed** (`/feed.xml` or `/rss.xml`, linked via `<link rel="alternate" type="application/rss+xml" ...>`) — fast freshness discovery for blogs and changelogs.
- **OpenAPI spec** (`/openapi.json` or `/.well-known/api-catalog`) — if you offer a developer API.
- **MCP Server Card** (`/.well-known/mcp/server-card.json`) — if you host an MCP server.
