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


def test_custom_questions_are_exclusive_and_public(draft):
    for questions, url in [(["Password"], ""), (["What do you do?"], "https://example.org")]:
        with pytest.raises(draft.DraftError):
            draft._validate(draft.Request(facts="RoomTempo serves studios.", questions=questions, url=url))


def test_chrome_checks_dropdown_and_long_form_without_submitting(draft, monkeypatch):
    from pathlib import Path
    from desktop_runtime.cu_browser.chrome import CHROME_BIN
    if not Path(CHROME_BIN).exists():
        pytest.skip("Google Chrome is required for the Mac integration check")
    async_playwright = pytest.importorskip("playwright.async_api").async_playwright
    from app.gtm import scrapy_leads

    html = """<form><label>Industry<select><option value="">Choose</option>
    <option value="1">Music</option><option disabled>Other</option></select></label>
    <label>Consent<select><option value="">Choose</option><option>Yes</option></select></label>
    <label>Prefilled<input value="private"></label><button>Submit</button></form>"""
    monkeypatch.setattr(scrapy_leads, "_fetch", lambda url: html)

    async def plan(workspace, venture, facts, fields, image):
        assert image and fields[0]["label"] == "Industry"
        if len(fields) == 1:
            assert fields[0]["options"] == ["Music"]
        return draft.Plan(answers=[draft.Choice(index=0, value="Music", evidence="Music")])

    monkeypatch.setattr(draft, "_plan", plan)

    async def check():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True)
            try:
                page = await browser.new_page(offline=True, java_script_enabled=False)
                for params in ({"url": "https://example.org"}, {"questions": ["Industry"] + [f"Question {i}" for i in range(12)]}):
                    run = draft.Run()
                    body = draft.Request(facts="Industry is Music", **params)
                    await draft._fill(page, run, body, "w", "v")
                    assert run.status.filled == ["Industry"]
                    assert len(run.status.skipped) == (12 if body.questions else 0)
                    assert await page.locator("button").count() == 0
                    assert await page.locator("select,textarea").first.input_value() == "Music"
            finally:
                await browser.close()
    asyncio.run(check())


def test_application_limits_use_browser_character_counts_and_single_line_fields(draft):
    facts = "Pilot 💡\nTeam"
    fields = [{"index": 0, "type": "text", "max": 7},
              {"index": 1, "type": "text", "max": 25},
              {"index": 2, "type": "textarea", "max": 25},
              {"index": 3, "type": "text", "max": 25, "minLength": 6}]
    plan = draft.Plan(answers=[draft.Choice(index=i, value=value, evidence=facts)
                               for i, value in enumerate(["Pilot 💡", facts, facts, "Pilot"])])
    assert draft._accepted(plan, fields, facts) == {2: (facts, facts)}


def test_private_copy_respects_accessible_names_limits_and_field_budget(draft, monkeypatch):
    from pathlib import Path
    from desktop_runtime.cu_browser.chrome import CHROME_BIN
    if not Path(CHROME_BIN).exists():
        pytest.skip("Google Chrome is required for the Mac integration check")
    async_playwright = pytest.importorskip("playwright.async_api").async_playwright
    from app.gtm import scrapy_leads

    html = """<form>
    <span id="q">Company</span><span id="sub">name</span>
    <input aria-labelledby="q sub" minlength=5 maxlength=20>
    <label>Sector<select><option disabled selected>Choose a sector</option>
      <option value="s">SaaS</option><optgroup disabled><option>Retail</option></optgroup></select></label>
    <label>Batch size<input type="number" min="2" max="30" step="2"></label>
    <label>Closed field<input maxlength=0></label>
    <label>Pitch<textarea maxlength="90"></textarea></label>
    <label>Website<input type=url></label>
    <label>Current customers<input type=number max=20></label>
    <label>Prior funding<input type=number min=1></label>
    <label>Billing region<select><option selected>Existing</option><option>Other</option></select></label>
    <input aria-label="Password" type=password>
    <button>Apply</button></form>"""
    facts = "CloudDesk\nSaaS\n3\nWe automate reviews.\nNo sign-up.\ninvalid\n40\n0"
    values = {"Company name": "CloudDesk", "Sector": "SaaS", "Batch size": "3", "Closed field": "X",
              "Pitch": "We automate reviews.\nNo sign-up.", "Website": "invalid",
              "Current customers": "40", "Prior funding": "0"}
    monkeypatch.setattr(scrapy_leads, "_fetch", lambda url: html)

    async def plan(workspace, venture, supplied, fields, image):
        assert supplied == facts and image
        assert [item["label"] for item in fields] == list(values)
        assert fields[1]["options"] == ["SaaS"]
        assert fields[3]["max"] == 0
        assert fields[2]["step"] == "2"
        return draft.Plan(answers=[draft.Choice(index=item["index"], value=values[item["label"]], evidence=facts)
                                   for item in fields])

    async def check():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True)
            try:
                page = await browser.new_page(offline=True, java_script_enabled=False)
                body = draft.Request(facts=facts, url="https://example.org")
                monkeypatch.setattr(draft, "_plan", plan)
                run = draft.Run()
                await draft._fill(page, run, body, "w", "v")
                assert run.status.filled == ["Company name", "Sector", "Pitch"]
                assert run.status.skipped == ["Batch size", "Closed field", "Website", "Current customers", "Prior funding"]
                assert await page.locator("input,select,textarea").evaluate_all("els => els.map(el => el.value)") == [
                    "CloudDesk", "SaaS", "", "", values["Pitch"], "", "", ""]
                assert await page.locator("button").count() == 0
                assert "Existing" not in await page.content()
                assert "Password" not in await page.content()

                async def many(workspace, venture, supplied, fields, image):
                    assert len(fields) == 32 and fields[0]["label"] == "Pitch 1"
                    return draft.Plan(answers=[])
                html_many = "<label>Consent<input></label>" + "".join(
                    f"<label>Pitch {i}<input></label>" for i in range(1, 35))
                monkeypatch.setattr(scrapy_leads, "_fetch", lambda url: html_many)
                monkeypatch.setattr(draft, "_plan", many)
                run = draft.Run()
                await draft._fill(page, run, body, "w", "v")
                assert "2 more" in run.status.message and "paste" in run.status.message.lower()
            finally:
                await browser.close()
    asyncio.run(check())


def test_private_chat_drafts_answers_from_approved_facts_without_submission(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from uuid import uuid4
    from tests.unit.product.test_computer_use_jobs import _client

    client = _client(tmp_path, monkeypatch)
    from app.api import browser_draft
    from app.credits import metered
    from app.db.supymem_models import IdeaRevision, IdeaSession
    from app.state import db
    from core.clock import utcnow

    venture = client.post("/ventures", json={"raw_idea": "Unconfirmed logistics software", "start": False}).json()
    path = f"/ventures/{venture['id']}/chat"
    conversation = client.post(path + "/conversations", json={"idempotency_key": "application-draft"}).json()
    calls = []

    def send(message):
        response = client.post(path, json={"message": message, "conversation_id": conversation["id"],
            "idempotency_key": uuid4().hex})
        assert response.status_code == 200, response.text
        assert not response.json().get("actions")
        return response.json()["body_md"]

    async def respond(messages, **kwargs):
        assert kwargs["purpose"] == "task.draft"
        assert kwargs["venture_id"] == venture["id"] and kwargs["workspace_id"] == venture["workspace_id"]
        data = json.loads(messages[1]["content"])
        calls.append(data)
        claim = "We review freight invoices."
        answers = [{"index": 0, "value": claim, "evidence": claim},
                   {"index": 1, "value": "$50,000", "evidence": claim}]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"answers": answers})))])

    monkeypatch.setattr(metered, "llm", respond)
    monkeypatch.setattr(browser_draft, "_run", lambda *args: pytest.fail("Chat must not launch a browser"))
    prompt = "Draft my YC application:\nWhat are you building?\nMonthly revenue?"
    assert "Facts:" in send(prompt)
    now = utcnow()
    common = dict(workspace_id=venture["workspace_id"], venture_id=venture["id"], created_at=now)
    with db()() as session:
        session.add(IdeaSession(id="draft-idea", case="know", state="confirmed", current_revision_id="draft-rev",
                                confirmed_revision_id="draft-rev", updated_at=now, **common))
        session.flush()
        session.add(IdeaRevision(id="draft-rev", session_id="draft-idea", rev=1, source="founder",
            summary="We review freight invoices.", **common))
        session.commit()
    result = send(prompt)
    assert "We review freight invoices." in result and "Needs your input" in result and "$50,000" not in result
    assert "Nothing submitted" in result
    assert "Unconfirmed logistics" not in calls[0]["facts"]
    assert [f["label"] for f in calls[0]["fields"]] == ["What are you building?", "Monthly revenue?"]
    assert "practice questions" in send("Can you fill out my YC application?")
    assert "We review freight invoices." in send("Draft application answers:\nFacts: We review freight invoices.\nQuestions: What does your company do?")
    assert calls[-1]["facts"] == "We review freight invoices."
    assert "Remove sensitive" in send("Draft application answers: Passport number?")
    assert "Paste the public questions" in send("Fill out this application: https://example.org")
    assert "We review freight invoices." in send("Answer my YC application questions:\n1. What are you building? 2. Revenue?")
    assert [f["label"] for f in calls[-1]["fields"]] == ["What are you building?", "Revenue?"]
    assert len(calls) == 4


@pytest.mark.parametrize("text", ["Do not fill out my YC application.", "How do I draft my YC application?",
                                   "Build a form builder", "Submit my YC application", "Draft a customer email"])
def test_other_requests_are_not_form_drafts(draft, text):
    from app.chat.form_draft import maybe_draft
    assert asyncio.run(maybe_draft("unrelated", text)) is None


def test_chat_fills_only_the_requested_private_copy_without_editing_the_idea(tmp_path, monkeypatch):
    from tests.unit.product.test_computer_use_jobs import _client

    client = _client(tmp_path, monkeypatch)
    from app.api import browser_draft
    from app.db.supymem_models import IdeaRevision
    from app.state import db

    venture = client.post("/ventures", json={"raw_idea": "Review invoices", "start": False}).json()
    path = f"/ventures/{venture['id']}/chat"
    chat = client.post(path + "/conversations", json={"idempotency_key": "private-form"}).json()
    opened = []

    async def run(draft, body, workspace, vid):
        assert workspace == venture["workspace_id"] and vid == venture["id"]
        opened.append(body)
        if body.on_site:
            draft.status.state = "waiting"
            draft.status.message = "Open the form in Chrome and sign in yourself if needed."
            draft.prepared.set()
            return
        draft.status.state = "ready"
        draft.status.message = "Filled 2 of 6 fields. Nothing was submitted."
        draft.status.answers = [{"label": "Company name", "value": "MenuSnap"}]
        draft.status.skipped = ["Funding"]
        draft.prepared.set()

    monkeypatch.setattr(browser_draft, "_run", run)
    prompt = ("Fill the practice YC application privately. Use these fictional facts only. "
              "Company name: MenuSnap. Founder: Alex Shah. Product: we turn uploaded café menus into accessible web pages. "
              "Location: Bengaluru, India. Progress: prototype only, no customers or revenue. Website: https://menusnap.example. "
              "Use the local practice form only. Leave missing information blank. Never submit it.")
    payload = {"message": prompt, "conversation_id": chat["id"], "idempotency_key": "fill-once"}
    with db()() as session:
        before = session.query(IdeaRevision).count()
    for _ in range(2):
        response = client.post(path, json=payload)
        assert response.status_code == 200, response.text
        answer = response.json()["body_md"]
        assert "Filled 2" in answer and "MenuSnap" in answer and "Funding" in answer
    assert len(opened) == 1 and not opened[0].url
    assert "Alex Shah" in opened[0].facts and "Review invoices" not in opened[0].facts
    def send(nonce, text):
        answer = client.post(path, json={**payload, "idempotency_key": nonce, "message": text})
        assert answer.status_code == 200
        return answer.json()["body_md"]

    link = "https://forms.example.org/apply"
    company = "MenuSnap makes accessible menus."
    request = f"Fill the original application at {link}."
    send("denied", request + " Do not open Chrome. Facts: " + company)
    assert len(opened) == 1
    assert "Filled 2" in send("ordinary", f"Fill the application at {link}. Facts: {company}")
    assert len(opened) == 2 and not opened[-1].on_site
    for _ in range(2):
        reply = send("online", request + " Facts: " + company)
        assert "Fill a form" in reply and "sign in" in reply and "Filled" not in reply
    assert len(opened) == 3 and opened[-1].on_site
    assert (opened[-1].url, opened[-1].facts) == (link, company)
    with db()() as session:
        assert session.query(IdeaRevision).count() == before
