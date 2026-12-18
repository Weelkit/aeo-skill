#!/usr/bin/env python3
"""Shared stdlib utilities for Weelkit Open AEO Skill.

Zero external dependencies (Python 3.9+ stdlib only). Single authoritative owner
for safe HTTP fetching, HTML/JSON-LD extraction, URL canonicalization,
brand-matching, citation channel classification, and workspace I/O.
"""

from __future__ import annotations

import base64
import gzip
import html as html_lib
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

DEFAULT_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Live AI search / retrieval bots vs training-only bots
SEARCH_AGENT_SPECS: List[Dict[str, str]] = [
    {
        "agent": "OAI-SearchBot",
        "operator": "OpenAI",
        "purpose": "Indexes pages for ChatGPT Search citations",
        "category": "search",
        "user_agent": (
            "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
            "compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot"
        ),
    },
    {
        "agent": "ChatGPT-User",
        "operator": "OpenAI",
        "purpose": "Fetches live pages on behalf of ChatGPT users",
        "category": "search",
        "user_agent": (
            "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
            "compatible; ChatGPT-User/1.0; +https://openai.com/bot"
        ),
    },
    {
        "agent": "Claude-SearchBot",
        "operator": "Anthropic",
        "purpose": "Indexes and fetches pages for Claude web search",
        "category": "search",
        "user_agent": (
            "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
            "compatible; Claude-SearchBot/1.0; +https://docs.anthropic.com"
        ),
    },
    {
        "agent": "ClaudeBot",
        "operator": "Anthropic",
        "purpose": "Reads pages for Anthropic search and answers",
        "category": "search",
        "user_agent": (
            "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
            "compatible; ClaudeBot/1.0; +claudebot@anthropic.com"
        ),
    },
    {
        "agent": "PerplexityBot",
        "operator": "Perplexity",
        "purpose": "Retrieves sources for Perplexity answers",
        "category": "search",
        "user_agent": (
            "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); "
            "compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot"
        ),
    },
]

TRAINING_BOT_TOKENS: List[Tuple[str, str]] = [
    ("GPTBot", "OpenAI model training"),
    ("Google-Extended", "Google Gemini training / grounding opt-out"),
    ("CCBot", "Common Crawl public archive"),
    ("anthropic-ai", "Anthropic bulk training"),
    ("Bytespider", "ByteDance training crawler"),
    ("Meta-ExternalAgent", "Meta AI crawler"),
]

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "gclid",
    "fbclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "srsltid",
}

REVIEW_DIRECTORIES = {
    "g2.com",
    "capterra.com",
    "getapp.com",
    "softwareadvice.com",
    "trustpilot.com",
    "trustradius.com",
    "alternativeto.net",
    "producthunt.com",
    "crunchbase.com",
    "clutch.co",
    "sourceforge.net",
    "saasworthy.com",
    "peerspot.com",
    "gartner.com",
    "yelp.com",
    "tripadvisor.com",
    "slashdot.org",
    "crozdesk.com",
    "saashub.com",
}

COMMUNITY_DOMAINS = {
    "reddit.com",
    "old.reddit.com",
    "news.ycombinator.com",
    "quora.com",
    "stackoverflow.com",
    "stackexchange.com",
    "github.com",
    "dev.to",
    "hashnode.com",
    "medium.com",
    "substack.com",
    "indiehackers.com",
    "discourse.org",
}

WAF_BODY_MARKERS = (
    "just a moment...",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "checking your browser",
    "enable javascript and cookies to continue",
    "verify you are human",
    "pardon our interruption",
    "access denied",
    "bot protection",
    "ddos-guard",
    "sucuri website firewall",
    "akamai ghost",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def normalize_domain(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "https://" + s
    try:
        parsed = urllib.parse.urlparse(s)
        host = (parsed.hostname or "").lower().strip(".")
    except Exception:
        host = s.lower().split("/")[0].split(":")[0].strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def normalize_public_url(raw: str, allow_private: bool = False) -> str:
    """Normalize a URL and reject invalid schemes or private/loopback targets by default."""
    s = (raw or "").strip()
    if not s:
        raise ValueError("URL cannot be empty")
    if not re.match(r"^https?://", s, re.IGNORECASE):
        s = "https://" + s
    parsed = urllib.parse.urlparse(s)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme}")
    host = (parsed.hostname or "").strip().lower()
    if not host or "." not in host:
        if not allow_private:
            raise ValueError(f"Invalid public hostname: {host or raw}")
    if not allow_private:
        if host in ("localhost", "0.0.0.0") or host.endswith((".local", ".internal", ".localhost")):
            raise ValueError(f"Refusing to probe local/private host: {host}")
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ValueError(f"Refusing to probe non-public IP: {host}")
        except ValueError as exc:
            if "Refusing" in str(exc):
                raise
            # Hostname rather than literal IP — check resolved IP quickly if resolvable
            try:
                infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
                for info in infos[:4]:
                    addr = info[4][0]
                    ip = ipaddress.ip_address(addr)
                    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                        raise ValueError(f"Host {host} resolves to private IP {addr}")
            except socket.gaierror:
                pass
    clean_path = parsed.path or "/"
    rebuilt = urllib.parse.urlunparse(
        (parsed.scheme.lower(), parsed.netloc, clean_path, "", parsed.query, "")
    )
    return rebuilt


def canonicalize_url(raw: str) -> str:
    """Strip fragments, tracking params, and trailing slash noise for deduplication."""
    s = (raw or "").strip()
    if not s:
        return ""
    if not re.match(r"^https?://", s, re.IGNORECASE):
        s = "https://" + s
    try:
        parsed = urllib.parse.urlparse(s)
    except Exception:
        return s
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
    filtered = [(k, v) for k, v in query_pairs if k.lower() not in TRACKING_PARAMS]
    filtered.sort()
    query = urllib.parse.urlencode(filtered, doseq=True)
    return urllib.parse.urlunparse((scheme, netloc, path, "", query, ""))


def is_same_site(url_or_host: str, own_domain: str) -> bool:
    own = normalize_domain(own_domain)
    host = normalize_domain(url_or_host)
    if not own or not host:
        return False
    return host == own or host.endswith("." + own)


def classify_citation_channel(raw_url: str) -> Tuple[str, str]:
    """Classify a cited URL into (channel, subchannel).

    Channels: reddit, youtube, linkedin, review_directory, community, github, wikipedia, web.
    """
    try:
        parsed = urllib.parse.urlparse(raw_url if "://" in raw_url else "https://" + raw_url)
    except Exception:
        return ("web", "")
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path or ""
    path_low = path.lower()

    if host == "reddit.com" or host.endswith(".reddit.com") or host == "redd.it":
        m = re.search(r"/r/([a-zA-Z0-9_]+)", path)
        sub = f"r/{m.group(1)}" if m else "reddit"
        return ("reddit", sub)

    if host in ("youtube.com", "m.youtube.com", "youtu.be") or host.endswith(".youtube.com"):
        if "/shorts/" in path_low:
            return ("youtube", "shorts")
        if "/watch" in path_low or host == "youtu.be":
            return ("youtube", "video")
        m = re.search(r"/@([a-zA-Z0-9_.-]+)", path)
        if m:
            return ("youtube", f"@{m.group(1)}")
        return ("youtube", "channel")

    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        if "/pulse/" in path_low:
            return ("linkedin", "pulse")
        if "/posts/" in path_low or "/feed/update/" in path_low:
            return ("linkedin", "post")
        if "/advice/" in path_low:
            return ("linkedin", "advice")
        if "/company/" in path_low:
            return ("linkedin", "company")
        return ("linkedin", "page")

    for d in REVIEW_DIRECTORIES:
        if host == d or host.endswith("." + d):
            return ("review_directory", d)

    if host == "github.com" or host.endswith(".github.com"):
        return ("github", "repo")

    if host == "wikipedia.org" or host.endswith(".wikipedia.org") or host == "wikidata.org":
        return ("wikipedia", host)

    for c in COMMUNITY_DOMAINS:
        if host == c or host.endswith("." + c):
            return ("community", c)

    return ("web", host)


def classify_content_format(raw_url: str, title: str = "") -> str:
    """Infer editorial content format from URL path + title."""
    try:
        parsed = urllib.parse.urlparse(raw_url if "://" in raw_url else "https://" + raw_url)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        path = (parsed.path or "").lower()
    except Exception:
        host, path = "", ""
    t = (title or "").lower().strip()

    channel, _ = classify_citation_channel(raw_url)
    if channel == "review_directory":
        return "review_directory"
    if channel in ("reddit", "youtube", "linkedin", "community"):
        return "community_or_video"
    if channel == "wikipedia":
        return "reference_wiki"

    if any(k in path for k in ("/pricing", "/plans", "/cost")) or "pricing" in t:
        return "pricing_page"
    if (
        any(k in path for k in ("/compare", "-vs-", "/vs/", "alternative", "/versus"))
        or any(k in t for k in (" vs ", " vs.", "alternative", "alternatives", "comparison"))
    ):
        return "comparison_page"
    if (
        any(k in path for k in ("/docs", "/documentation", "/api", "/reference", "/sdk"))
        or host.startswith("docs.")
    ):
        return "documentation"
    if (
        re.search(r"\b(best|top)\s+\d*\b", t)
        or re.search(r"/(best|top)-", path)
    ):
        return "listicle_roundup"
    if (
        any(k in path for k in ("/blog", "/guide", "/learn", "/resources", "/articles", "/glossary"))
        or any(k in t for k in ("guide", "how to", "tutorial", "what is"))
    ):
        return "editorial_guide"
    if any(k in path for k in ("/features", "/product", "/solutions", "/platform", "/use-cases")):
        return "product_page"
    if path in ("", "/"):
        return "homepage"
    return "article_or_page"


@dataclass
class HttpResponse:
    url: str
    final_url: str
    status: int
    headers: Dict[str, str]
    body: bytes
    elapsed_ms: int
    error: str = ""
    redirect_chain: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        ct = self.headers.get("content-type", "")
        m = re.search(r"charset=([a-zA-Z0-9_-]+)", ct, re.IGNORECASE)
        enc = m.group(1) if m else "utf-8"
        try:
            return self.body.decode(enc, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class _RedirectTracker(urllib.request.HTTPRedirectHandler):
    def __init__(self, max_redirects: int = 6):
        super().__init__()
        self.chain: List[str] = []
        self.max_redirects = max_redirects

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if len(self.chain) >= self.max_redirects:
            raise urllib.error.HTTPError(newurl, code, "Too many redirects", headers, fp)
        self.chain.append(f"{code} -> {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _ssl_context(verify_ssl: bool = True) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if not verify_ssl:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def fetch_url(
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 12.0,
    max_bytes: int = 2_000_000,
    user_agent: str = DEFAULT_BROWSER_UA,
    verify_ssl: bool = True,
) -> HttpResponse:
    """Safe stdlib HTTP GET with gzip/deflate decoding and redirect tracking."""
    req_headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if headers:
        req_headers.update(headers)

    tracker = _RedirectTracker()
    opener = urllib.request.build_opener(
        tracker,
        urllib.request.HTTPSHandler(context=_ssl_context(verify_ssl)),
    )
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    started = time.monotonic()

    def _decode_body(raw: bytes, hdrs: Dict[str, str]) -> bytes:
        ce = hdrs.get("content-encoding", "").lower()
        try:
            if "gzip" in ce:
                return gzip.decompress(raw)
            if "deflate" in ce:
                try:
                    return zlib.decompress(raw)
                except zlib.error:
                    return zlib.decompress(raw, -zlib.MAX_WBITS)
        except Exception:
            return raw
        return raw

    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes)
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            body = _decode_body(raw, hdrs)
            elapsed = int((time.monotonic() - started) * 1000)
            return HttpResponse(
                url=url,
                final_url=resp.geturl() or url,
                status=getattr(resp, "status", 200) or 200,
                headers=hdrs,
                body=body,
                elapsed_ms=elapsed,
                redirect_chain=tracker.chain,
            )
    except urllib.error.HTTPError as err:
        elapsed = int((time.monotonic() - started) * 1000)
        try:
            raw = err.read(min(max_bytes, 128_000))
        except Exception:
            raw = b""
        hdrs = {k.lower(): v for k, v in (err.headers.items() if err.headers else [])}
        body = _decode_body(raw, hdrs)
        return HttpResponse(
            url=url,
            final_url=err.geturl() or url,
            status=err.code,
            headers=hdrs,
            body=body,
            elapsed_ms=elapsed,
            error=str(err.reason),
            redirect_chain=tracker.chain,
        )
    except Exception as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        return HttpResponse(
            url=url,
            final_url=url,
            status=0,
            headers={},
            body=b"",
            elapsed_ms=elapsed,
            error=str(exc),
            redirect_chain=tracker.chain,
        )


def post_json(
    url: str,
    payload: Any,
    *,
    headers: Optional[Dict[str, str]] = None,
    basic_auth: Optional[Tuple[str, str]] = None,
    timeout: float = 30.0,
    max_bytes: int = 4_000_000,
    user_agent: str = "WeelkitOpenAEOSkill/1.1 (+https://github.com/Weelkit/aeo-skill)",
    verify_ssl: bool = True,
) -> HttpResponse:
    """Safe stdlib HTTP POST with JSON payload, optional Basic Auth, and gzip decoding."""
    data = json.dumps(payload).encode("utf-8")
    req_headers: Dict[str, str] = {
        "User-Agent": user_agent,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
    }
    if basic_auth:
        token = base64.b64encode(f"{basic_auth[0]}:{basic_auth[1]}".encode("utf-8")).decode("ascii")
        req_headers["Authorization"] = f"Basic {token}"
    if headers:
        req_headers.update(headers)

    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_ssl_context(verify_ssl)),
    )
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    started = time.monotonic()

    def _decode(raw: bytes, hdrs: Dict[str, str]) -> bytes:
        ce = hdrs.get("content-encoding", "").lower()
        try:
            if "gzip" in ce:
                return gzip.decompress(raw)
            if "deflate" in ce:
                try:
                    return zlib.decompress(raw)
                except zlib.error:
                    return zlib.decompress(raw, -zlib.MAX_WBITS)
        except Exception:
            return raw
        return raw

    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes)
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            elapsed = int((time.monotonic() - started) * 1000)
            return HttpResponse(
                url=url,
                final_url=resp.geturl() or url,
                status=getattr(resp, "status", 200) or 200,
                headers=hdrs,
                body=_decode(raw, hdrs),
                elapsed_ms=elapsed,
            )
    except urllib.error.HTTPError as err:
        elapsed = int((time.monotonic() - started) * 1000)
        try:
            raw = err.read(min(max_bytes, 256_000))
        except Exception:
            raw = b""
        hdrs = {k.lower(): v for k, v in (err.headers.items() if err.headers else [])}
        return HttpResponse(
            url=url,
            final_url=err.geturl() or url,
            status=err.code,
            headers=hdrs,
            body=_decode(raw, hdrs),
            elapsed_ms=elapsed,
            error=str(err.reason),
        )
    except Exception as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        return HttpResponse(
            url=url,
            final_url=url,
            status=0,
            headers={},
            body=b"",
            elapsed_ms=elapsed,
            error=str(exc),
        )


def load_local_env(workspace_dir: str | Path = "aeo") -> Dict[str, str]:
    """Load optional BYOK env vars from process env, aeo/.env, and ./.env (shell env wins).

    Never mutates secret files or prints values.
    """
    merged: Dict[str, str] = {}
    candidates = [Path(".env"), Path(workspace_dir) / ".env"]
    for p in candidates:
        if not p.is_file():
            continue
        try:
            for raw_line in p.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and v:
                    merged[k] = v
        except Exception:
            continue
    # Shell environment always overrides .env files
    for k, v in os.environ.items():
        if v:
            merged[k] = v
    return merged


def get_env(key: str, workspace_dir: str | Path = "aeo", default: str = "") -> str:
    return load_local_env(workspace_dir).get(key, default).strip()


def is_bot_blocked(status: int, headers: Dict[str, str], body_text: str) -> bool:
    """Detect WAF / Cloudflare / JS-challenge walls."""
    if headers.get("cf-mitigated", "").strip().lower() == "challenge":
        return True
    if status in (403, 429, 503):
        return True
    low = (body_text or "")[:20000].lower()
    if any(m in low for m in WAF_BODY_MARKERS):
        return True
    return False


def is_html_response(headers: Dict[str, str], body_text: str) -> bool:
    ct = headers.get("content-type", "").lower()
    if "text/html" in ct or "application/xhtml" in ct:
        return True
    head = (body_text or "").lstrip()[:200].lower()
    return head.startswith("<!doctype html") or head.startswith("<html")


class ParsedHTMLPage:
    def __init__(self) -> None:
        self.title: str = ""
        self.meta_description: str = ""
        self.meta_robots: str = ""
        self.canonical: str = ""
        self.lang: str = ""
        self.h1: List[str] = []
        self.h2: List[str] = []
        self.h3: List[str] = []
        self.visible_text: str = ""
        self.word_count: int = 0
        self.links: List[Tuple[str, str]] = []  # (href, anchor_text)
        self.json_ld_raw: List[str] = []
        self.json_ld_objects: List[Dict[str, Any]] = []
        self.json_ld_types: List[str] = []
        self.json_ld_errors: List[str] = []
        self.feeds: List[str] = []
        self.landmarks: Set[str] = set()
        self.tables_count: int = 0
        self.lists_count: int = 0
        self.published_dates: List[str] = []
        self.csr_markers: List[str] = []
        self.og_tags: Dict[str, str] = {}


class _PageHTMLParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}
    LANDMARK_TAGS = {"main", "article", "header", "nav", "footer", "section", "aside"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = ParsedHTMLPage()
        self._skip_depth = 0
        self._in_title = False
        self._in_heading: Optional[str] = None
        self._heading_buf: List[str] = []
        self._title_buf: List[str] = []
        self._in_jsonld = False
        self._jsonld_buf: List[str] = []
        self._in_a = False
        self._a_href = ""
        self._a_buf: List[str] = []
        self._text_parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "html" and attr_map.get("lang"):
            self.page.lang = attr_map["lang"].strip()

        if t in self.LANDMARK_TAGS:
            self.page.landmarks.add(t)
        if t == "table":
            self.page.tables_count += 1
        if t in ("ul", "ol"):
            self.page.lists_count += 1
        if t == "time" and attr_map.get("datetime"):
            self.page.published_dates.append(attr_map["datetime"].strip())

        if t == "script":
            stype = attr_map.get("type", "").lower()
            if "ld+json" in stype:
                self._in_jsonld = True
                self._jsonld_buf = []
            self._skip_depth += 1
            return

        if t in self.SKIP_TAGS:
            self._skip_depth += 1
            return

        if t == "title":
            self._in_title = True
            self._title_buf = []
        elif t in ("h1", "h2", "h3"):
            self._in_heading = t
            self._heading_buf = []
        elif t == "a":
            self._in_a = True
            self._a_href = attr_map.get("href", "").strip()
            self._a_buf = []
        elif t == "meta":
            name = attr_map.get("name", "").lower().strip()
            prop = attr_map.get("property", "").lower().strip()
            content = attr_map.get("content", "").strip()
            if name == "description" and content and not self.page.meta_description:
                self.page.meta_description = content
            elif name == "robots" and content:
                self.page.meta_robots = content.lower()
            elif prop.startswith("og:") and content:
                self.page.og_tags[prop] = content
            elif prop in ("article:published_time", "article:modified_time") and content:
                self.page.published_dates.append(content)
        elif t == "link":
            rel = attr_map.get("rel", "").lower()
            href = attr_map.get("href", "").strip()
            ltype = attr_map.get("type", "").lower()
            if "canonical" in rel.split() and href and not self.page.canonical:
                self.page.canonical = href
            if "alternate" in rel.split() and href and any(
                ft in ltype for ft in ("rss", "atom", "feed+json")
            ):
                self.page.feeds.append(href)
        elif t == "div":
            div_id = attr_map.get("id", "").lower()
            if div_id in ("root", "app", "__next", "__nuxt"):
                self.page.csr_markers.append(f"#{div_id}")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script":
            if self._in_jsonld:
                raw = "".join(self._jsonld_buf).strip()
                if raw:
                    self.page.json_ld_raw.append(raw)
                self._in_jsonld = False
                self._jsonld_buf = []
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return

        if t in self.SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return

        if t == "title" and self._in_title:
            self.page.title = re.sub(r"\s+", " ", "".join(self._title_buf)).strip()
            self._in_title = False
        elif t == self._in_heading:
            txt = re.sub(r"\s+", " ", "".join(self._heading_buf)).strip()
            if txt:
                getattr(self.page, t).append(txt)
            self._in_heading = None
        elif t == "a" and self._in_a:
            anchor = re.sub(r"\s+", " ", "".join(self._a_buf)).strip()
            if self._a_href:
                self.page.links.append((self._a_href, anchor))
            self._in_a = False
            self._a_href = ""

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._jsonld_buf.append(data)
            return
        if self._skip_depth > 0:
            return
        if self._in_title:
            self._title_buf.append(data)
            return
        if self._in_heading:
            self._heading_buf.append(data)
        if self._in_a:
            self._a_buf.append(data)
        stripped = data.strip()
        if stripped:
            self._text_parts.append(stripped)


def _extract_jsonld_types(obj: Any, found: List[str]) -> None:
    if isinstance(obj, dict):
        t = obj.get("@type")
        if isinstance(t, str) and t.strip():
            found.append(t.strip())
        elif isinstance(t, list):
            for item in t:
                if isinstance(item, str) and item.strip():
                    found.append(item.strip())
        for v in obj.values():
            _extract_jsonld_types(v, found)
    elif isinstance(obj, list):
        for item in obj:
            _extract_jsonld_types(item, found)


def parse_html_page(html_text: str, base_url: str = "") -> ParsedHTMLPage:
    parser = _PageHTMLParser()
    try:
        parser.feed(html_text or "")
        parser.close()
    except Exception:
        pass
    page = parser.page
    page.visible_text = re.sub(r"\s+", " ", " ".join(parser._text_parts)).strip()
    page.word_count = len(re.findall(r"\b\w+\b", page.visible_text))

    # Resolve relative links & feeds if base_url given
    if base_url:
        resolved_links: List[Tuple[str, str]] = []
        for href, anchor in page.links:
            if href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            resolved_links.append((urllib.parse.urljoin(base_url, href), anchor))
        page.links = resolved_links
        if page.canonical:
            page.canonical = urllib.parse.urljoin(base_url, page.canonical)
        page.feeds = [urllib.parse.urljoin(base_url, f) for f in page.feeds]

    # Parse JSON-LD blocks cleanly
    seen_types: List[str] = []
    for raw in page.json_ld_raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                page.json_ld_objects.append(parsed)
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict):
                        page.json_ld_objects.append(item)
            _extract_jsonld_types(parsed, seen_types)
        except json.JSONDecodeError as exc:
            page.json_ld_errors.append(f"Invalid JSON-LD block: {exc.msg} (line {exc.lineno})")
    # Deduplicate preserving order
    page.json_ld_types = list(dict.fromkeys(seen_types))
    return page


def parse_robots_txt(robots_text: str) -> Dict[str, Dict[str, List[str]]]:
    """Parse robots.txt into {ua_lower: {'allow': [...], 'disallow': [...]}}."""
    rules: Dict[str, Dict[str, List[str]]] = {}
    current_uas: List[str] = []
    seen_directive = False
    for raw_line in (robots_text or "").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip().lower()
        val = val.strip()
        if key == "user-agent":
            if seen_directive:
                current_uas = []
                seen_directive = False
            ua = val.lower()
            if ua:
                current_uas.append(ua)
                rules.setdefault(ua, {"allow": [], "disallow": []})
        elif key in ("allow", "disallow") and current_uas:
            seen_directive = True
            for ua in current_uas:
                rules[ua][key].append(val)
    return rules


def evaluate_robots_for_agent(
    rules: Dict[str, Dict[str, List[str]]],
    agent_token: str,
    path: str = "/",
) -> Tuple[bool, str]:
    """Evaluate robots.txt longest-match rule for an agent token at path."""
    if not rules:
        return (True, "no robots.txt rules")
    token = agent_token.lower()
    matched_group = None
    matched_name = ""
    if token in rules:
        matched_group = rules[token]
        matched_name = agent_token
    else:
        for ua_key, grp in rules.items():
            if ua_key != "*" and ua_key in token:
                matched_group = grp
                matched_name = ua_key
                break
    if matched_group is None and "*" in rules:
        matched_group = rules["*"]
        matched_name = "*"
    if matched_group is None:
        return (True, "no matching User-agent block")

    best_len = -1
    best_allow = True
    best_rule = "allowed by default"

    def _matches(pattern: str, target_path: str) -> bool:
        if pattern == "":
            return False
        regex = re.escape(pattern).replace(r"\*", ".*")
        if regex.endswith(r"\$"):
            regex = regex[:-2] + "$"
        return re.match("^" + regex, target_path) is not None

    for pat in matched_group.get("disallow", []):
        if _matches(pat, path) and len(pat) > best_len:
            best_len = len(pat)
            best_allow = False
            best_rule = f"User-agent: {matched_name} -> Disallow: {pat}"

    for pat in matched_group.get("allow", []):
        if _matches(pat, path) and len(pat) >= best_len:
            best_len = len(pat)
            best_allow = True
            best_rule = f"User-agent: {matched_name} -> Allow: {pat}"

    return (best_allow, best_rule)


def extract_urls_from_text(text: str) -> List[str]:
    """Extract clean HTTP(S) URLs from markdown or plain text."""
    if not text:
        return []
    raw_urls = re.findall(r"https?://[^\s<>()\[\]\"'`]+", text)
    cleaned: List[str] = []
    seen: Set[str] = set()
    for u in raw_urls:
        u = u.rstrip(".,;:!?)'\"")
        if len(u) < 10:
            continue
        c = canonicalize_url(u)
        if c and c not in seen:
            seen.add(c)
            cleaned.append(c)
    return cleaned


def brand_mentioned_in_text(
    text: str,
    brand_name: str,
    aliases: Iterable[str] = (),
    domain: str = "",
    not_confused_with: Optional[List[Dict[str, Any]]] = None,
) -> bool:
    """Case-insensitive word-boundary brand detection avoiding substring & name-collision false positives."""
    if not text:
        return False

    # If name-collision rules are configured, inspect sentence-by-sentence and skip
    # sentences that clearly refer to a colliding entity (e.g., "Atlas Copco" vs "Atlas").
    collision_entries = not_confused_with or []
    if collision_entries:
        sentences = re.split(r"(?<=[.!?\n])\s+", text)
        kept: List[str] = []
        for sent in sentences:
            s_low = sent.lower()
            is_collision = False
            for entry in collision_entries:
                if not isinstance(entry, dict):
                    continue
                c_name = (entry.get("name") or "").strip().lower()
                c_dom = normalize_domain(entry.get("domain") or "")
                c_terms = [str(t).strip().lower() for t in (entry.get("terms") or []) if str(t).strip()]
                if (c_name and c_name in s_low) or (c_dom and c_dom in s_low) or any(t in s_low for t in c_terms):
                    is_collision = True
                    break
            if not is_collision:
                kept.append(sent)
        text = " ".join(kept)
        if not text.strip():
            return False

    low = text.lower()
    terms = [brand_name] + list(aliases or [])
    if domain:
        dom = normalize_domain(domain)
        if dom:
            terms.append(dom)
    for term in terms:
        t = (term or "").strip().lower()
        if len(t) < 2:
            continue
        if "." in t:
            if t in low:
                return True
        else:
            if re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", low):
                return True
    return False


def ensure_workspace(workspace_dir: str | Path) -> Path:
    root = Path(workspace_dir)
    for sub in ("", "data", "offsite", "snapshots", "raw"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def append_jsonl(path: Path, record: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except json.JSONDecodeError:
            continue
    return out


def escape_html(s: Any) -> str:
    return html_lib.escape(str(s or ""), quote=True)
