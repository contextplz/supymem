import asyncio

import pytest

from tests.company_os_harness import load_company_os_app


@pytest.fixture()
def draft():
    load_company_os_app()
    from app.api import browser_draft
    return browser_draft


@pytest.mark.parametrize("url", ["https://localhost", "http://example.org", "https://example.org/?key=value",
                                  "https://127.0.0.1", "file:///home", "https://example.org/#token"])
def test_only_public_blank_forms(draft, url):
    with pytest.raises(draft.DraftError):
        draft._validate(draft.Request(url=url, facts="Our tool helps bakery owners."))


def test_only_known_fields_with_source_quotes_and_valid_lengths(draft):
    facts = "RoomTempo makes booking software for eight studios."
    fields = [{"index": i, "max": 10} for i in range(4)]
    proposed = draft.Plan(answers=[
        draft.Choice(index=0, value="RoomTempo", evidence="RoomTempo"),
        draft.Choice(index=1, value="invented", evidence="nowhere"),
        draft.Choice(index=2, value="too long for this form", evidence="eight studios"),
        draft.Choice(index=3, value="unknown", evidence=""),
        draft.Choice(index=9, value="extra", evidence="RoomTempo"),
    ])
    assert draft._accepted(proposed, fields, facts) == {0: ("RoomTempo", "RoomTempo")}


def test_only_one_draft_per_venture_and_stop_is_scoped(draft, monkeypatch):
    monkeypatch.setattr(draft, "_owner", lambda v: "w")
    monkeypatch.setattr(draft, "is_sample_workspace", lambda w: False)
    monkeypatch.setattr(draft, "_runs", {})

    async def wait(run, *args):
        await run.stop.wait()

    monkeypatch.setattr(draft, "_run", wait)

    async def check():
        body = draft.Request(facts="Eight studios use RoomTempo.")
        status = await draft.start("one", body)
        assert await draft.current("two") is None
        with pytest.raises(draft.HTTPException) as duplicate:
            await draft.start("one", body)
        assert duplicate.value.status_code == 409
        with pytest.raises(draft.HTTPException) as other:
            await draft.stop("two", status.id)
        assert other.value.status_code == 404
        assert (await draft.stop("one", status.id)).state == "closed"
    asyncio.run(check())


def test_draft_uses_registered_vision_route(draft, monkeypatch):
    from types import SimpleNamespace
    from app.credits import metered
    from app.core.providers_local import model_for_purpose
    from llm_gateway.routing import resolve_tier

    async def respond(messages, *, purpose, **kwargs):
        tier = resolve_tier(purpose)
        assert model_for_purpose(purpose, tier, {"vision": "gpt-6.3-astra"}) == "gpt-6.3-astra"
        assert messages[1]["content"][1]["type"] == "image_url"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"answers":[]}'))])

    monkeypatch.setattr(metered, "llm", respond)
    assert not asyncio.run(draft._plan("w", "v", "Our company", [], b"test")).answers


def test_contact_details_and_numbers_must_appear_in_the_source(draft):
    facts = "Our website is https://example.org and 7 studios renewed."
    fields = [{"index": i, "max": 200, "type": kind} for i, kind in enumerate(
        ("email", "tel", "url", "number", "textarea", "url"))]
    values = ["help@example.org", "5550102", "https://made-up.org", "70",
              "We earned $750", "https://example.org"]
    answers = [draft.Choice(index=i, value=value, evidence=facts) for i, value in enumerate(values)]
    assert draft._accepted(draft.Plan(answers=answers), fields, facts) == {5: (values[-1], facts)}
