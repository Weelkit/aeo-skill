#!/usr/bin/env python3
"""Deterministic unit & integration tests for Weelkit Open AEO Skill scripts."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _aeo_common as common
import analyze_retrieval
import api_visibility
import build_report
import connectors_status
import dataforseo_enrich
import diff_snapshots
import directory_matcher
import generate_assets
import gsc_import
import offsite_intel
import record_run


class TestAeoCommon(unittest.TestCase):
    def test_public_url_validation_rejects_private_and_bad_schemes(self) -> None:
        with self.assertRaises(ValueError):
            common.normalize_public_url("http://localhost:3000")
        with self.assertRaises(ValueError):
            common.normalize_public_url("http://127.0.0.1/admin")
        with self.assertRaises(ValueError):
            common.normalize_public_url("http://192.168.1.5/")
        with self.assertRaises(ValueError):
            common.normalize_public_url("ftp://example.com/file")
        self.assertEqual(
            common.normalize_public_url("http://localhost:3000", allow_private=True),
            "http://localhost:3000/",
        )

    def test_canonicalize_strips_tracking_params_and_fragment(self) -> None:
        u = "https://Example.com/pricing/?utm_source=chatgpt.com&plan=pro&ref=home#faq"
        self.assertEqual(common.canonicalize_url(u), "https://example.com/pricing?plan=pro")

    def test_robots_parsing_separates_search_from_training(self) -> None:
        robots = """
        # Allow live search bots
        User-agent: OAI-SearchBot
        Allow: /

        User-agent: GPTBot
        Disallow: /

        User-agent: *
        Disallow: /admin
        Allow: /
        """
        rules = common.parse_robots_txt(robots)
        self.assertTrue(common.evaluate_robots_for_agent(rules, "OAI-SearchBot", "/")[0])
        self.assertFalse(common.evaluate_robots_for_agent(rules, "GPTBot", "/")[0])
        self.assertTrue(common.evaluate_robots_for_agent(rules, "PerplexityBot", "/pricing")[0])
        self.assertFalse(common.evaluate_robots_for_agent(rules, "PerplexityBot", "/admin/settings")[0])

    def test_html_and_jsonld_parsing_with_malformed_block(self) -> None:
        html = """<!doctype html>
        <html lang="en">
        <head>
          <title>Acme CMS — Headless CMS</title>
          <meta name="description" content="Open-source headless CMS for developers." />
          <link rel="canonical" href="/pricing" />
          <link rel="alternate" type="application/rss+xml" href="/feed.xml" />
          <script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"Acme"},{"@type":"SoftwareApplication","name":"Acme CMS"}]}</script>
          <script type="application/ld+json">{ invalid json</script>
        </head>
        <body>
          <main>
            <h1>Acme CMS Pricing</h1>
            <h2>Plans</h2>
            <time datetime="2026-12-01">Dec 1, 2026</time>
            <table><tr><th>Plan</th><th>Price</th></tr><tr><td>Starter</td><td>$29/mo</td></tr></table>
            <a href="/docs">Docs</a>
          </main>
          <script>var ignored = "should not count as visible words";</script>
        </body>
        </html>"""
        page = common.parse_html_page(html, base_url="https://acme.example.com/pricing")
        self.assertEqual(page.title, "Acme CMS — Headless CMS")
        self.assertEqual(page.canonical, "https://acme.example.com/pricing")
        self.assertEqual(page.feeds, ["https://acme.example.com/feed.xml"])
        self.assertIn("Organization", page.json_ld_types)
        self.assertIn("SoftwareApplication", page.json_ld_types)
        self.assertEqual(len(page.json_ld_errors), 1)
        self.assertEqual(page.tables_count, 1)
        self.assertIn("main", page.landmarks)
        self.assertNotIn("should not count", page.visible_text)

    def test_channel_and_format_classification(self) -> None:
        self.assertEqual(
            common.classify_citation_channel("https://www.reddit.com/r/nextjs/comments/abc123/best_cms/"),
            ("reddit", "r/nextjs"),
        )
        self.assertEqual(
            common.classify_citation_channel("https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
            ("youtube", "video"),
        )
        self.assertEqual(
            common.classify_citation_channel("https://www.linkedin.com/pulse/aeo-guide-2026/"),
            ("linkedin", "pulse"),
        )
        self.assertEqual(
            common.classify_citation_channel("https://www.g2.com/products/acme/reviews"),
            ("review_directory", "g2.com"),
        )
        self.assertEqual(
            common.classify_content_format("https://acme.com/compare/acme-vs-strapi", "Acme vs Strapi"),
            "comparison_page",
        )
        self.assertEqual(
            common.classify_content_format("https://acme.com/pricing", "Pricing"),
            "pricing_page",
        )

    def test_brand_mention_word_boundaries_and_name_collisions(self) -> None:
        self.assertFalse(common.brand_mentioned_in_text("Use Google Docs for writing", "Go"))
        self.assertTrue(common.brand_mentioned_in_text("We recommend Go for backend services", "Go"))
        self.assertTrue(common.brand_mentioned_in_text("Check out acme.io for pricing", "Acme", domain="acme.io"))
        collisions = [{"name": "Atlas Copco", "domain": "atlascopco.com", "terms": ["compressors", "industrial"]}]
        self.assertFalse(
            common.brand_mentioned_in_text(
                "Atlas Copco builds industrial air compressors worldwide.",
                "Atlas",
                not_confused_with=collisions,
            )
        )
        self.assertTrue(
            common.brand_mentioned_in_text(
                "Atlas Copco builds compressors. For cloud deployments, Atlas (atlas.dev) is a strong choice.",
                "Atlas",
                domain="atlas.dev",
                not_confused_with=collisions,
            )
        )


class TestEndToEndWorkspacePipeline(unittest.TestCase):
    def test_record_retrieval_offsite_assets_report_and_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "aeo"
            common.ensure_workspace(ws)

            common.write_json(
                ws / "site-profile.json",
                {
                    "brand": "AcmeCMS",
                    "aliases": ["Acme CMS"],
                    "domain": "acmecms.dev",
                    "category": "headless CMS",
                    "summary": "Open-source headless CMS for Astro and Next.js teams.",
                    "starting_price": 29,
                    "currency": "USD",
                    "competitors": ["Strapi", "Sanity"],
                    "facts": ["Free tier includes 1 project.", "Starter is $29/month."],
                },
            )
            common.write_json(
                ws / "readiness.json",
                {
                    "domain": "acmecms.dev",
                    "target_url": "https://acmecms.dev/",
                    "score": 88,
                    "stage": 3,
                    "stage_name": "Agent-Readable",
                    "stage_summary": "Ready for AI agents.",
                    "agent_probes": [
                        {
                            "agent": "OAI-SearchBot",
                            "operator": "OpenAI",
                            "purpose": "ChatGPT Search",
                            "robots_allowed": True,
                            "http_status": 200,
                            "reachable": True,
                        }
                    ],
                    "top_fixes": [
                        {
                            "id": "llms_txt",
                            "title": "Add /llms.txt",
                            "stage": "Discovery",
                            "impact": "medium",
                            "detail": "Missing /llms.txt",
                            "action": "Deploy generated llms.txt",
                        }
                    ],
                },
            )

            # Record 2 unbranded runs + 1 brand recall run with hallucination
            r1 = record_run.build_run_record(
                prompt_id="p01",
                prompt="Best self-hosted headless CMS for Astro?",
                bucket="unbranded_discovery",
                engine="perplexity",
                answer_text="Strapi and Sanity are popular options. We recommend AcmeCMS for Astro teams because of its clean static build.",
                brand="AcmeCMS",
                domain="acmecms.dev",
                competitors=["Strapi", "Sanity"],
                cited_urls=[
                    {"url": "https://acmecms.dev/docs/astro", "title": "Astro Guide"},
                    {"url": "https://www.reddit.com/r/astro/comments/xyz/best_cms/", "title": "Best CMS for Astro"},
                ],
                fanout_queries=["best self hosted headless cms astro"],
            )
            r2 = record_run.build_run_record(
                prompt_id="p02",
                prompt="Best Strapi alternatives for small SaaS?",
                bucket="comparison",
                engine="chatgpt",
                answer_text="Sanity is the top choice for many teams looking for a Strapi alternative.",
                brand="AcmeCMS",
                domain="acmecms.dev",
                competitors=["Strapi", "Sanity"],
                cited_urls=[
                    {"url": "https://www.g2.com/products/strapi/competitors/alternatives", "title": "Strapi Alternatives on G2"},
                ],
            )
            r3 = record_run.build_run_record(
                prompt_id="b01",
                prompt="What is AcmeCMS pricing?",
                bucket="brand_recall",
                engine="chatgpt",
                answer_text="AcmeCMS starts at $99/month with no free tier.",
                brand="AcmeCMS",
                domain="acmecms.dev",
                competitors=["Strapi", "Sanity"],
                factual_issues=["Stated $99/month and no free tier; actual is Free tier + $29/mo Starter."],
            )
            r4_no_answer = record_run.build_run_record(
                prompt_id="p03",
                prompt="Best headless CMS for small agencies?",
                bucket="unbranded_discovery",
                status="no_answer",
                engine="google_ai",
                answer_text="",
                brand="AcmeCMS",
                domain="acmecms.dev",
                competitors=["Strapi", "Sanity"],
            )
            for rec in (r1, r2, r3, r4_no_answer):
                common.append_jsonl(ws / "data" / "runs.jsonl", rec)

            # Test retrieval JSON parsing (ChatGPT-style payload with dropped own page)
            raw_chatgpt = ws / "raw" / "chatgpt-p02.json"
            common.write_json(
                raw_chatgpt,
                {
                    "mapping": {
                        "n1": {
                            "message": {
                                "metadata": {
                                    "search_model_queries": {"queries": ["strapi alternatives 2026", "acmecms vs strapi"]},
                                    "search_result_groups": [
                                        {
                                            "domain": "acmecms.dev",
                                            "entries": [{"url": "https://acmecms.dev/compare/strapi", "title": "Acme vs Strapi"}],
                                        },
                                        {
                                            "domain": "g2.com",
                                            "entries": [{"url": "https://www.g2.com/products/strapi/competitors/alternatives", "title": "G2"}],
                                        },
                                    ],
                                    "content_references": [
                                        {
                                            "items": [
                                                {"url": "https://www.g2.com/products/strapi/competitors/alternatives", "title": "G2"}
                                            ]
                                        }
                                    ],
                                }
                            }
                        }
                    }
                },
            )
            ret = analyze_retrieval.analyze_retrieval_files([raw_chatgpt], own_domain="acmecms.dev")
            common.write_json(ws / "data" / "retrieval.json", ret)
            self.assertEqual(len(ret["top_fanout_queries"]), 2)
            self.assertEqual(len(ret["dropped_own_pages"]), 1)
            self.assertEqual(ret["dropped_own_pages"][0]["url"], "https://acmecms.dev/compare/strapi")

            # Rebuild aggregates & verify strict unbranded vs brand recall split + no_answer exclusion
            vis = record_run.rebuild_aggregates(ws)
            self.assertEqual(vis["unbranded_discovery"]["runs"], 2)
            self.assertEqual(vis["unbranded_discovery"]["no_answer_runs"], 1)
            self.assertEqual(vis["unbranded_discovery"]["mention_rate_pct"], 50.0)
            self.assertEqual(vis["unbranded_discovery"]["citation_rate_pct"], 50.0)
            self.assertEqual(vis["brand_recall"]["runs"], 1)
            self.assertEqual(vis["brand_recall"]["mention_rate_pct"], 100.0)
            self.assertTrue((ws / "data" / "citations.csv").exists())

            # Test offsite intelligence generation
            off = offsite_intel.build_offsite_plan(ws)
            self.assertEqual(off["counts"]["reddit"], 1)
            self.assertEqual(off["counts"]["review_directory"], 1)
            self.assertTrue((ws / "offsite" / "reddit-targets.md").exists())

            # Test asset generator (training disallowed mode)
            assets = generate_assets.generate_assets(ws, allow_training_bots=False)
            self.assertEqual(len(assets["files"]), 3)
            robots_txt = (ws / "generated" / "robots-ai-snippet.txt").read_text(encoding="utf-8")
            self.assertIn("User-agent: OAI-SearchBot\nAllow: /", robots_txt)
            self.assertIn("User-agent: GPTBot\nDisallow: /", robots_txt)
            llms_txt = (ws / "generated" / "llms.txt").read_text(encoding="utf-8")
            self.assertIn("# AcmeCMS", llms_txt)

            # Test HTML report generation & XSS-safe closing script escaping
            report_path = build_report.build_html_report(ws)
            html_out = report_path.read_text(encoding="utf-8")
            self.assertIn("Local AEO Report — AcmeCMS", html_out)
            self.assertIn("r/astro", html_out)
            self.assertIn("acmecms.dev/compare/strapi", html_out)

            # Test snapshot diff
            base_snap = {
                "date": "2026-12-01",
                "readiness_score": 70,
                "unbranded_discovery": {"mention_rate_pct": 25.0, "citation_rate_pct": 10.0, "recommendation_rate_pct": 0.0},
                "hallucination_count": 3,
                "own_cited_urls": [],
            }
            latest_snap = common.read_json(next((ws / "snapshots").glob("*.json")))
            d = diff_snapshots.diff_snapshots(base_snap, latest_snap)
            self.assertEqual(d["readiness_score"]["delta"], 18)
            self.assertEqual(d["unbranded_mention_rate_pct"]["delta"], 25.0)
            self.assertEqual(d["hallucinations"]["delta"], -2)
            self.assertIn("https://acmecms.dev/docs/astro", d["newly_cited_own_urls"])


class TestLocalFirstConnectors(unittest.TestCase):
    def test_env_loader_and_connectors_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "aeo"
            common.ensure_workspace(ws)
            (ws / ".env").write_text(
                '# comment\nDATAFORSEO_LOGIN="user@example.com"\nexport DATAFORSEO_PASSWORD=secret\nOPENROUTER_API_KEY=sk-or-test\n',
                encoding="utf-8",
            )
            info = connectors_status.inspect_connectors(ws)
            by_id = {c["id"]: c for c in info["byok_connectors"]}
            self.assertTrue(by_id["dataforseo"]["connected"])
            self.assertTrue(by_id["openrouter"]["connected"])
            self.assertFalse(by_id["exa"]["connected"])
            # Ensure no secret values ever appear in serialized status output
            raw_dump = json.dumps(info)
            self.assertNotIn("sk-or-test", raw_dump)
            self.assertNotIn("secret", raw_dump)

    def test_dataforseo_parsers_and_openrouter_extractor(self) -> None:
        serp_res = {
            "items": [
                {
                    "type": "ai_overview",
                    "markdown": "AcmeCMS is a strong Astro CMS.",
                    "references": [{"url": "https://acmecms.dev/docs/astro", "title": "Astro Docs"}],
                },
                {
                    "type": "people_also_ask",
                    "items": [{"title": "What is the best headless CMS for Astro?"}],
                },
            ]
        }
        ans, cites, paa = dataforseo_enrich.extract_ai_overview_from_serp(serp_res)
        self.assertIn("AcmeCMS", ans)
        self.assertEqual(len(cites), 1)
        self.assertEqual(paa, ["What is the best headless CMS for Astro?"])
        self.assertTrue(dataforseo_enrich.is_noise_backlink_domain("free-seo-directory.xyz", 2))
        self.assertFalse(dataforseo_enrich.is_noise_backlink_domain("techcrunch.com", 900))

        or_payload = {
            "choices": [
                {
                    "message": {
                        "content": "Perplexity recommends AcmeCMS.",
                        "annotations": [
                            {"type": "url_citation", "url_citation": {"url": "https://acmecms.dev/", "title": "AcmeCMS"}}
                        ],
                    }
                }
            ],
            "citations": ["https://www.reddit.com/r/astro/comments/123/cms/"],
        }
        or_ans, or_cites = api_visibility.extract_openrouter_answer_and_citations(or_payload)
        self.assertIn("AcmeCMS", or_ans)
        self.assertEqual(len(or_cites), 2)

    def test_gsc_csv_and_ga4_referrals_flow_into_gaps_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "aeo"
            common.ensure_workspace(ws)
            pages_csv = ws / "raw" / "Pages.csv"
            pages_csv.write_text(
                "Top pages,Clicks,Impressions,CTR,Position\n"
                "https://acmecms.dev/pricing,420,9500,4.42%,3.2\n"
                "https://acmecms.dev/tiny,2,10,20%,8.0\n",
                encoding="utf-8",
            )
            ga4_json = ws / "raw" / "ga4.json"
            common.write_json(
                ga4_json,
                [
                    {"source": "chatgpt.com", "landing_page": "/pricing", "sessions": 145, "conversions": 12},
                    {"source": "perplexity.ai", "landing_page": "/docs/astro", "sessions": 88, "conversions": 6},
                ],
            )
            gsc_res = gsc_import.import_gsc_data(ws, csv_paths=[pages_csv])
            self.assertEqual(len(gsc_res["google_winners_not_cited_by_ai"]), 1)
            self.assertEqual(gsc_res["google_winners_not_cited_by_ai"][0]["url"], "https://acmecms.dev/pricing")

            ref_res = gsc_import.import_ai_referrals(ws, ga4_json)
            self.assertEqual(ref_res["total_ai_sessions"], 233)
            self.assertEqual(ref_res["total_conversions"], 18)

            record_run.rebuild_aggregates(ws)
            gaps = common.read_json(ws / "data" / "gaps.json")
            self.assertTrue(any(g.get("category") == "gsc_ai_gap" for g in gaps["items"]))

            html_text = build_report.build_html_report(ws).read_text(encoding="utf-8")
            self.assertIn("Google Search Console", html_text)
            self.assertIn("AI Referral Traffic", html_text)
            self.assertIn("ChatGPT", html_text)

    def test_directory_matcher_ranking_ai_boost_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "aeo"
            common.ensure_workspace(ws)
            common.write_json(
                ws / "site-profile.json",
                {
                    "brand": "Weelkit",
                    "domain": "weelkit.com",
                    "category": "AI visibility & AEO platform",
                    "summary": "Autonomous AI search visibility tracker and AEO platform.",
                    "starting_price": 49,
                    "currency": "USD",
                    "facts": ["Tracks 11 AI engines."],
                },
            )
            common.write_json(
                ws / "data" / "citations.json",
                {"domains": [{"domain": "g2.com", "citations": 5}]},
            )
            common.write_json(
                ws / "data" / "backlinks.json",
                {"quality_referring_domains": [{"domain": "producthunt.com", "rank": 90}]},
            )
            fixture_catalog = ws / "raw" / "fixture-dirs.json"
            common.write_json(
                fixture_catalog,
                [
                    {"name": "Product Hunt", "url": "https://www.producthunt.com", "domain_rating": 91, "link_type": "Dofollow", "pricing": "Free", "category": "🚀 Startup Directory", "description": "Already linked"},
                    {"name": "G2", "url": "https://www.g2.com", "domain_rating": 86, "link_type": "Nofollow", "pricing": "Free", "category": "⭐️ Review Directory", "description": "Software reviews"},
                    {"name": "FutureTools", "url": "https://www.futuretools.io", "domain_rating": 72, "link_type": "Dofollow", "pricing": "Free", "category": "🤖 AI Directory", "description": "AI tools list"},
                    {"name": "LowDR Farm", "url": "https://spammy.example.org", "domain_rating": 12, "link_type": "Dofollow", "pricing": "Free", "category": "🤖 AI Directory", "description": "Too low DR"},
                    {"name": "Paid Only", "url": "https://paidonly.example.org", "domain_rating": 80, "link_type": "Dofollow", "pricing": "Paid", "category": "🤖 AI Directory", "description": "Paid"},
                ],
            )
            res = directory_matcher.match_directories(ws, input_file=fixture_catalog, min_dr=40)
            names = [d["name"] for d in res["directories"]]
            # Product Hunt skipped (already linked), LowDR skipped, Paid skipped; G2 ranked #1 due to AI-cited boost!
            self.assertEqual(names, ["G2", "FutureTools"])
            self.assertEqual(res["skipped_already_linked"], 1)
            self.assertEqual(res["ai_cited_matches"], 1)
            self.assertTrue((ws / "offsite" / "backlink-directories.csv").exists())
            md_text = (ws / "offsite" / "backlink-directories.md").read_text(encoding="utf-8")
            self.assertIn("Grounded Submission Kit", md_text)
            self.assertIn("Weelkit", md_text)

            html_text = build_report.build_html_report(ws).read_text(encoding="utf-8")
            self.assertIn("High-Authority Backlink", html_text)
            self.assertIn("AI Cited (5x)", html_text)


if __name__ == "__main__":
    unittest.main()
