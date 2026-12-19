"""Bounded samples of public sites. Search results supply URLs, never evidence."""
import asyncio
from collections import Counter
from itertools import islice
import re
from urllib.parse import urljoin, urlsplit

import httpx
from lxml import etree, html
from tldextract import TLDExtract

from app.gtm.enrich import classify
from app.gtm.scrapy_leads import _seed_url
from app.intake.assets import public_site_url
from app.research import local_providers
from app.tools.reader import _HIDDEN_STYLE

_domains = TLDExtract(suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True)


def _domain(url: str | None) -> str:
    if (not isinstance(url, str) or not url.startswith(("https://", "http://"))
            or not _seed_url(url) or not public_site_url(url)):
        return ""
    host = (urlsplit(url).hostname or "").rstrip(".").removeprefix("www.")
    return _domains(host).top_domain_under_public_suffix or host


def _plain(text: str) -> str:
    return " ".join(re.sub(r"(?:https?://|javascript:|data:)\S+", "", text, flags=re.I).split())


def _excerpt(page: str, url: str, metadata: dict) -> tuple[str, str]:
    title = metadata.get("title")
    if not isinstance(title, str) or not title.strip():
        title = urlsplit(url).hostname or ""
    if str(metadata.get("contentType", "")).split(";")[0].lower() == "application/pdf":
        text = _plain(page)
        return title, f"PDF document: {text}" if text else ""

    doc = html.document_fromstring(page)
    title = doc.findtext(".//title") or title
    for node in doc.xpath("//*"):
        if node.tag in {"title", "script", "style", "template", "noscript", "iframe", "svg"} or (
                "hidden" in node.attrib or node.get("aria-hidden") == "true" or _HIDDEN_STYLE.search(node.get("style", ""))):
            if node is doc:
                return title, ""
            node.drop_tree()

    files = []
    for link in doc.xpath("//a[@href]"):
        try:
            target = urljoin(url, link.get("href"))
            if not _domain(target):
                raise ValueError
        except ValueError:
            link.drop_tree()
            continue
        suffix = re.search(r"\.(pdf|docx?|xlsx?|csv|pptx?|jpe?g|png|webp)$", urlsplit(target).path, re.I)
        label = _plain(" ".join(link.itertext())) or link.get("aria-label") or link.xpath("string(.//img/@alt)")
        if suffix:
            files.append(f"{label[:100]} (link ending in .{suffix[1].upper()})")
            link.drop_tree()
        elif not link.text_content().strip():
            link.text = label
    # Preserve observed file links even when a long page pushes them past the excerpt.
    return title, _plain(" ".join([" ".join(dict.fromkeys(files))[:700], *doc.itertext()]))


def _segment(query: str) -> str:
    # Sampling on the condition being tested would bias the observed match rate.
    prefix = re.split(r"\bfor (?:the phrase|evidence that)\b", query, maxsplit=1, flags=re.I)
    audience, *rest = re.split(r"\b(?:websites|sites|pages)\b", prefix[0], maxsplit=1, flags=re.I)
    if not rest:
        return query
    audience = re.sub(r"^public\b\s*", "", audience.strip(), flags=re.I)
    location = rest[0] if len(prefix) > 1 else re.split(r"\bfor\b", rest[0], maxsplit=1, flags=re.I)[0]
    return " ".join(part for part in (audience, re.sub(r"^of\s+", "", location.strip(), flags=re.I)) if part) or query


def _clip(text: str, start: int, end: int) -> str:
    """A cropped word could turn 'design up' into a false 'sign up' match."""
    part = text[start:end]
    if start and re.match(r"\w\w", text[start-1:start+1]):
        part = re.sub(r"^\w+", "", part)
    if end < len(text) and re.match(r"\w\w", text[end-1:end+1]):
        part = re.sub(r"\b\w+$", "", part)
    return part


def _evidence_passages(text: str, audience: str, condition: str) -> str:
    """Find relevant passages, not verdicts. Return only original, contiguous text between gaps."""
    def terms(value: str) -> set[str]:
        # Short prefixes let related words like approve and approval select the same passage.
        return {word.casefold() for word in re.findall(r"\b(?:[A-Z]{2,3}\b|[^\W\d_]{4,5})", value)}

    spans = [(0, 500), (len(text) - 400, len(text))]
    windows = [(i, terms(text[i:i + 220])) for i in range(0, len(text), 220)]
    # Prefer distinctive terms over repeated navigation and category labels.
    frequency = Counter(word for _, words in windows for word in words)
    business = terms(audience)
    # A business may name its city without naming the country in the query.
    location = re.search(r"\b(?:based in|headquartered in|located in|head office in)\b", text, re.I)
    if location:
        spans.append((max(0, location.start() - 100), location.start() + 120))
    for wanted, padding in ((terms(condition) - business, 110), (business, 0 if location else 110)):
        start, found = max(windows, key=lambda item: sum(1 / frequency[w] for w in wanted & item[1]))
        if wanted & found:
            spans.append((max(0, start - padding), start + 220 + padding))
            for left, right in spans:
                business -= terms(text[left:right])
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return " … ".join(_clip(text, start, end) for start, end in merged)


def _passages(text: str, phrase: str, query: str = "") -> str:
    """Keep the business introduction, a literal match and the address within the model budget."""
    if len(text) > 1800 and not phrase:
        criterion = re.split(r"\bfor evidence that\b", query, maxsplit=1, flags=re.I)
        if len(criterion) == 2:
            return _evidence_passages(text, _segment(query), criterion[1])
    if len(text) <= 1800 or not phrase:
        return _clip(text, 0, 1800)
    match = re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, phrase.split())) + r"(?!\w)", text, re.I)
    tail = _clip(text, len(text) - 400, len(text))
    if not match or match.end() <= 1390 or match.start() >= len(text) - 400:
        return " … ".join((_clip(text, 0, 1390), tail))
    middle = _clip(text, match.start() - 140, match.end() + 140)
    return " … ".join((_clip(text, 0, 1000), middle, tail))


async def read_sites(query: str, limit: int) -> list[dict]:
    """Read up to 20 distinct sites. Only unbilled reads can replace failed pages."""
    from app.autopilot.outreach import _AGGREGATORS
    from app.signals.local_reader import site_sample_html

    if limit <= 0 or not query.strip():
        return []
    limit = min(limit, 20)
    deadline = asyncio.get_running_loop().time() + 60
    settings = local_providers._values()
    provider = settings.get("provider") or "builtin"
    segment = _segment(query.strip())
    signal = re.search(r'for the phrase [“"]([^”"]{1,64})[”"]', query, re.I)
    phrase = signal[1] if signal else ""
    # Preserve configured search limits for providers that bill by batch or cap result counts.
    pool = 2 * limit if provider in {"builtin", "openai"} else limit
    attempts = limit if settings.get("firecrawl_url") or provider in {"tavily", "firecrawl"} else 2 * limit
    queries = [f"{segment} official websites"]
    if provider == "openai":
        queries = [f"Find {pool} distinct official websites for {segment}. "
                   "One official homepage per business. Exclude directories and lists. Keep snippets short."]
    elif provider == "builtin":
        queries.append(segment)

    async def read(url: str) -> dict | None:
        remaining = min(8, deadline - asyncio.get_running_loop().time())
        if remaining <= 0:
            return None
        try:
            async with asyncio.timeout(remaining):
                token = site_sample_html.set(True)
                try:
                    page = await local_providers.fetch_page(url, timeout_s=remaining, main_only=False)
                finally:
                    site_sample_html.reset(token)
            metadata = getattr(page, "metadata", {})
            final = metadata.get("url", metadata.get("sourceURL", url))
            if not (domain := _domain(final)) or domain in _AGGREGATORS or not page.strip():
                return None
            title, text = _excerpt(page, final, metadata)
            if text and classify(final, title) == "company":
                return {"url": final, "title": _clip(_plain(title), 0, 200), "excerpt": _passages(text, phrase, query)}
        except (ValueError, OSError, httpx.HTTPError, etree.ParserError):
            return None
        return None

    results = {}
    attempted = set()

    def candidates(hits):
        for hit in hits:
            url = hit.get("url") if isinstance(hit, dict) else None
            domain = _domain(url)
            if (domain and domain not in attempted and domain not in results and domain not in _AGGREGATORS
                    and classify(url, str(hit.get("title") or "")) == "company"):
                attempted.add(domain)
                yield url

    for index, search in enumerate(queries):
        if len(results) >= limit or len(attempted) >= attempts or deadline <= asyncio.get_running_loop().time():
            break
        if index and (local_providers._values().get("provider") or "builtin") != "builtin":
            break
        with local_providers.collect_search_diagnostics() as diagnostics:
            try:
                async with asyncio.timeout_at(deadline):
                    hits = await local_providers.local_search(search, limit=pool)
            except (ValueError, TimeoutError, httpx.HTTPError):
                if index:
                    break  # Optional built-in expansion must not discard earlier reads.
                raise
        urls = candidates(hits)
        while batch := list(islice(urls, min(2, limit - len(results), attempts - len(attempted)))):
            for row in await asyncio.gather(*(read(site) for site in batch), return_exceptions=True):
                if isinstance(row, BaseException):
                    raise row
                if row:
                    results.setdefault(_domain(row["url"]), row)
        if any(item.get("reason") in {"search_engine_limited", "search_budget_exhausted"} for item in diagnostics.values()):
            break
    return list(results.values())
