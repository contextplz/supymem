"""Bounded samples of public sites. Search results supply URLs, never evidence."""
import asyncio
import re
from urllib.parse import urljoin, urlsplit

import httpx
from lxml import etree, html
from tldextract import TLDExtract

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


async def read_sites(query: str, limit: int) -> list[dict]:
    """Read at most 20 sites, in search order, counting the final domain only once."""
    if limit <= 0 or not query.strip():
        return []
    limit = min(limit, 20)
    deadline = asyncio.get_running_loop().time() + 60
    async with asyncio.timeout(60):
        hits = await local_providers.local_search(query, limit=limit)
    candidates = {}
    for hit in hits:
        url = hit.get("url") if isinstance(hit, dict) else None
        if domain := _domain(url):
            candidates.setdefault(domain, url)
            if len(candidates) == limit:
                break

    async def read(url: str) -> dict | None:
        remaining = min(8, deadline - asyncio.get_running_loop().time())
        if remaining <= 0:
            return None
        try:
            async with asyncio.timeout(remaining):
                page = await local_providers.fetch_page(url, timeout_s=remaining, main_only=False)
            metadata = getattr(page, "metadata", {})
            final = metadata.get("url", metadata.get("sourceURL", url))
            if not _domain(final) or not page.strip():
                return None
            title, text = _excerpt(page, final, metadata)
            if text:
                return {"url": final, "title": _plain(title)[:200], "excerpt": text[:1800]}
        except (ValueError, OSError, httpx.HTTPError, etree.ParserError):
            return None
        return None

    results = {}
    urls = list(candidates.values())
    # Avoid queuing additional billed reads after an account or credit failure.
    for index in range(0, len(urls), 2):
        batch = [read(url) for url in urls[index:index + 2]]
        for row in await asyncio.gather(*batch, return_exceptions=True):
            if isinstance(row, BaseException):
                raise row
            if row:
                results.setdefault(_domain(row["url"]), row)
    return list(results.values())
