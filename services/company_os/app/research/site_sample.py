"""Bounded samples of public sites. Search results supply URLs, never evidence."""
import asyncio
import re
from collections import Counter
from collections.abc import Callable
from itertools import islice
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
    """Rank passages for the reader. Keep quotes verbatim and show gaps explicitly."""
    def terms(value: str) -> set[str]:
        # Match UK with U.K. and approve with approval, without changing the source.
        words = re.findall(r"\b(?:(?:[A-Z]\.){2,3}|[A-Z]{2,3}\b|[^\W\d_]{4,6})", value)
        return {word.replace(".", "").casefold() for word in words}

    spans = [(0, 440), (len(text) - 240, len(text))]
    # Overlap so a heading and its description can fall on either side of a boundary.
    windows = [(i, terms(text[i:i + 300])) for i in range(0, len(text), 80)]
    frequency = Counter(word for _, words in windows for word in words)
    business = terms(audience)
    signal = terms(condition) - business - {"they", "that", "their", "these", "with", "from", "your"}
    location = re.search(r"\b(?:based in|headquartered in|located|head office in)\b", text, re.I)
    if location:
        spans.append((max(0, location.start() - 110), location.start() + 170))
    # At most three middle passages. Prefer a company's own description to later news and links.
    for wanted in (business, signal, signal):
        if len(spans) == 5:
            break
        def score(item: tuple[int, set[str]], wanted=wanted) -> float:
            start, found = item
            return sum(1 + 1 / frequency[w] for w in wanted & found) / (1 + start / len(text))

        start, found = max(windows, key=score, default=(0, set()))
        if wanted & found:
            spans.append((max(0, start - 30), start + 330))
            windows = [item for item in windows if abs(item[0] - start) >= 300]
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


async def read_site(query: str, url: str, deadline: float | None = None) -> dict | None:
    """Read one approved URL. Search snippets are never included in the evidence."""
    from app.autopilot.outreach import _AGGREGATORS
    from app.signals.local_reader import site_sample_html

    if not _domain(url):
        return None
    signal = re.search(r'for the phrase [“"]([^”"]{1,64})[”"]', query, re.I)
    phrase = signal[1] if signal else ""
    remaining = 8 if deadline is None else min(8, deadline - asyncio.get_running_loop().time())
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


async def _searches(query: str, limit: int, deadline: float):
    """Yield a second pool only on the built-in provider and only when requested."""
    settings = local_providers._values()
    provider = settings.get("provider") or "builtin"
    segment = _segment(query.strip())
    # Preserve configured search limits for providers that bill by batch or cap result counts.
    pool = 2 * limit if provider in {"builtin", "openai"} else limit
    queries = [f"{segment} official websites"]
    if provider == "openai":
        queries = [f"Find {pool} distinct official websites for {segment}. "
                   "One official homepage per business. Exclude directories and lists. Keep snippets short."]
    elif provider == "builtin":
        queries.append(segment)

    for index, search in enumerate(queries):
        if deadline <= asyncio.get_running_loop().time():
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
        yield hits
        if any(item.get("reason") in {"search_engine_limited", "search_budget_exhausted"} for item in diagnostics.values()):
            break


def _candidates(hits, seen: set[str]):
    from app.autopilot.outreach import _AGGREGATORS

    for hit in hits:
        url = hit.get("url") if isinstance(hit, dict) else None
        domain = _domain(url)
        if (domain and domain not in seen and domain not in _AGGREGATORS
                and classify(url, str(hit.get("title") or "")) == "company"):
            seen.add(domain)
            yield url


async def candidates(query: str, limit: int, exclude: set[str]) -> list[str]:
    """Find distinct businesses once for the whole screen, without selecting on the answer."""
    deadline = asyncio.get_running_loop().time() + 60
    urls = []
    seen = set(exclude)
    async for hits in _searches(query, limit, deadline):
        urls.extend(islice(_candidates(hits, seen), limit - len(urls)))
        if len(urls) >= limit:
            break
    return urls


async def read_sites(query: str, limit: int, screened: list[str] | None = None,
                     active: Callable[[], bool] | None = None) -> list[dict]:
    """A founder-specified screen counts every attempt, even for unbilled, unreadable pages."""
    if limit <= 0 or not query.strip() or active and not active():
        return []
    limit = min(limit, 20)
    deadline = asyncio.get_running_loop().time() + 60
    settings = local_providers._values()
    provider = settings.get("provider") or "builtin"
    paid = settings.get("firecrawl_url") or provider in {"tavily", "firecrawl"}
    attempts = limit if paid or screened is not None else 2 * limit
    screened = [] if screened is None else screened
    results = {}
    seen = set(screened)
    async for hits in _searches(query, limit, deadline):
        urls = _candidates(hits, seen)
        while batch := list(islice(urls, min(2, limit - len(results), attempts - len(screened)))):
            if active and not active():
                return []
            screened.extend(_domain(url) for url in batch)
            for row in await asyncio.gather(*(read_site(query, url, deadline) for url in batch), return_exceptions=True):
                if isinstance(row, BaseException):
                    raise row
                if row:
                    domain = _domain(row["url"])
                    seen.add(domain)
                    results.setdefault(domain, row)
        if len(results) >= limit or len(screened) >= attempts:
            break
        if active and not active():
            return []
    return list(results.values())
