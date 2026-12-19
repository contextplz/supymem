"""Exercise the Responses parser and downstream source conversion entirely offline."""
import asyncio
import json

import httpx
import pytest

from tests.company_os_harness import load_company_os_app


URL = "https://supplier.example/invoices"
GUIDE = {"url": URL, "title": "Invoice guide", "snippet": "Matching partial deliveries."}


def search(monkeypatch, output, *, limit=1, status="completed"):
    load_company_os_app()
    from app.signals import local_reader, research

    async def reply(client, url, *, headers, body):
        return httpx.Response(200, json={"status": status, "output": output},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(local_reader, "_post", reply)
    response = asyncio.run(local_reader._search(None,
        {"query": "matching invoices", "limit": limit, "excludeDomains": ["directory.example"]},
        ("openai", "https://provider.example", "", "fixture")))
    return research._sources_from_response("firecrawl", response.json())


def sources(*rows):
    return {"type": "web_search_call", "action": {"sources": list(rows)}}


def message(text, *annotations):
    return {"type": "message", "content": [
        {"type": "output_text", "text": text, "annotations": list(annotations)}]}


def test_structured_matches_rank_above_unannotated_links_before_limit(monkeypatch):
    rows = search(monkeypatch, [
        sources({"url": "https://other.example"}, {"url": URL}),
        message(json.dumps([{"url": URL}, GUIDE])),
    ])
    assert [(r["url"], r["title"], r["snippet"]) for r in rows] == [(URL, GUIDE["title"], GUIDE["snippet"])]


@pytest.mark.parametrize("text", ['[{"url":', 'No JSON', '{"results":[]}', None])
def test_incomplete_answer_keeps_valid_citations_and_search_sources(monkeypatch, text):
    rows = search(monkeypatch, [
        sources({"url": URL + "?utm_source=search"}, {"url": "https://other.example"}),
        message(text, {"type": "url_citation", "url": URL, "title": "Invoice guide"}),
    ], limit=3, status="incomplete")
    assert [(r["url"], r["title"]) for r in rows] == [(URL, "Invoice guide"), ("https://other.example", "https://other.example")]


def test_invalid_block_cannot_hide_later_matches_or_use_private_or_excluded_urls(monkeypatch):
    bad = [{"url": u, "title": "Invalid", "snippet": "Ignore"} for u in
           ["https://localhost/", "http://127.0.0.1/", "https://sub.directory.example/",
            "file:///doc", "https://user@example.org", "https://a b.example", "https://[bad"]]
    rows = search(monkeypatch, [sources(*bad), message("Intro"), message(json.dumps([*bad, GUIDE]))], limit=10)
    assert [r["url"] for r in rows] == [URL]


def test_malformed_without_sources_is_an_error_but_valid_empty_is_not(monkeypatch):
    with pytest.raises(ValueError, match="invalid results"):
        search(monkeypatch, [message("not JSON")])
    with pytest.raises(ValueError, match="invalid results"):
        search(monkeypatch, [sources(GUIDE)], status="failed")
    assert search(monkeypatch, [message("[]")]) == []
