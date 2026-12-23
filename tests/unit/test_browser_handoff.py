"""Real Chrome, synthetic pages. A founder owns navigation, sign-in and submission."""
import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

from tests.company_os_harness import load_company_os_app

URL = "https://forms.example.org/apply"
FACTS = "MapWeave checks trail maps for tour operators."
FORM = """<form><h1>Company</h1><label>Company name<input id="name"></label>
<label>What do you do?<textarea id="offer"></textarea></label>
<label>Team size<input id="size" type="text"></label>
<label>Existing answer<input value="non-public answer"></label>
<label>Private account identifier<input autocomplete="username"></label>
<label>Owner email<input type="email"></label><label>Payment card<input></label>
<label hidden>Hidden field<input></label><button>Submit</button></form>"""


@pytest.fixture
def forms(monkeypatch):
    load_company_os_app()
    from app.api import browser_draft as forms
    from app.ventures import lifecycle

    monkeypatch.setattr(forms, "_owner", lambda _: "workspace")
    monkeypatch.setattr(forms, "is_sample_workspace", lambda _: False)
    monkeypatch.setattr(forms, "_runs", {})
    monkeypatch.setattr(lifecycle, "is_paused", lambda _: False)
    return forms


def test_site_work_requires_an_explicit_https_origin(forms):
    for args in ({}, {"questions": ["What do you do?"]}, {"url": "https://localhost/"},
                 {"url": "https://forms.example.org/apply?private=data"}):
        with pytest.raises(forms.DraftError):
            forms._validate(forms.Request(on_site=True, facts=FACTS, **args))
    assert forms.Request(url=URL, facts=FACTS).on_site is False


@pytest.mark.parametrize("stop", [True, False], ids=["stop", "timeout"])
def test_stalled_chrome_tab_releases_the_venture(forms, monkeypatch, stop):
    from unittest.mock import AsyncMock

    pw = pytest.importorskip("playwright.async_api")
    driver = AsyncMock()
    browser = driver.__aenter__.return_value.chromium.launch.return_value
    monkeypatch.setattr(pw, "async_playwright", lambda: driver)
    opening = asyncio.Event()

    async def stalled(**kwargs):
        opening.set()
        await asyncio.Event().wait()

    browser.new_page.side_effect = stalled
    if not stop:
        timeout = asyncio.timeout
        monkeypatch.setattr(asyncio, "timeout", lambda _: timeout(0))

    async def check():
        status = await forms.start("venture", forms.Request(on_site=True, url=URL, facts=FACTS))
        run = forms._runs["venture"]
        await asyncio.wait_for(opening.wait(), 1)
        if stop:
            closed = await asyncio.wait_for(forms.stop("venture", status.id), 1)
            assert closed.state == "closed"
        else:
            await asyncio.wait_for(run.task, 1)
            assert run.status.state == "failed" and "Chrome" in run.status.message
        assert run.task.done() and run.form is None
        browser.close.assert_awaited_once()

    asyncio.run(check())


def test_save_uses_checked_values_once_and_respects_the_owner_and_stop(forms, monkeypatch, tmp_path):
    from app.api import desktop_documents as documents
    from app.ventures import lifecycle

    class Form:
        site = "https://forms.example.org"
        indices = [0]

        async def fill(self, values, active):
            active()
            assert values == {0: "MapWeave"}

    monkeypatch.setenv("COMPANY_OS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(documents, "_mac", lambda: True)
    monkeypatch.setattr(documents, "open_document", lambda *_: False)
    save = documents.save_document
    waiting, release = asyncio.Event(), asyncio.Event()

    async def paused_save(app, text):
        result = await save(app, text)
        waiting.set()
        await release.wait()
        return result

    monkeypatch.setattr(documents, "save_document", paused_save)

    async def check():
        run = forms.Run(form=Form())
        forms._runs["venture"] = run
        run.remember([], ["Team size"])
        assert run.status.notes is None
        run.status = forms.Status(state="review", site=Form.site, review_id="1" * 32,
            answers=[{"label": "Company", "value": "MapWeave", "evidence": FACTS}])
        args = ("venture", run.status.id)
        approved = forms.Selection(review_id=run.status.review_id, selected=[0])
        ready = await forms.fill_answers(*args, approved)
        choice = forms.Review(review_id=ready.notes.review_id)
        with pytest.raises(forms.ValidationError):
            forms.Review(review_id=ready.notes.review_id, content="An unverified edit")
        with pytest.raises(HTTPException):
            await forms.save_answers("other", args[1], choice)
        with monkeypatch.context() as scoped:
            def denied(_):
                raise HTTPException(403)
            scoped.setattr(forms, "_owner", denied)
            with pytest.raises(HTTPException) as retired:
                await forms.save_answers(*args, choice)
            assert retired.value.status_code == 403
        with monkeypatch.context() as scoped:
            scoped.setattr(forms, "looks_like_secret", lambda _: True)
            with pytest.raises(HTTPException) as unsafe:
                await forms.save_answers(*args, choice)
            assert unsafe.value.status_code == 422
        monkeypatch.setattr(documents, "_mac", lambda: False)
        with pytest.raises(HTTPException):
            await forms.save_answers(*args, choice)
        monkeypatch.setattr(documents, "_mac", lambda: True)
        monkeypatch.setattr(lifecycle, "is_paused", lambda _: True)
        with pytest.raises(HTTPException):
            await forms.save_answers(*args, choice)
        monkeypatch.setattr(lifecycle, "is_paused", lambda _: False)
        assert not list(tmp_path.rglob("*.txt"))
        saving = asyncio.create_task(forms.save_answers(*args, choice))
        try:
            await asyncio.wait_for(waiting.wait(), 3)
            await forms.save_answers(*args, choice)
        finally:
            release.set()
        receipt = await saving
        assert "couldn’t verify" in receipt.notes.message
        assert len(list(tmp_path.rglob("*.txt"))) == 1
        assert FACTS not in receipt.notes.model_dump_json()
        await forms.stop(*args)
        assert not run.status.notes and not run.checked and not run.missing

    asyncio.run(check())


def test_unavailable_and_unchanged_forms_do_not_offer_new_copies(forms, monkeypatch):
    from app.api import desktop_documents

    run = forms.Run()
    checked = [{"label": "Company", "value": "MapWeave"}]
    monkeypatch.setattr(desktop_documents, "_mac", lambda: False)
    run.remember(checked, ["Team size"])
    assert not run.checked and not run.missing and not run.status.notes
    monkeypatch.setattr(desktop_documents, "_mac", lambda: True)
    run.remember(checked, ["Team size"])
    run.status.notes.message = "Saved"
    run.remember(checked, ["Team size"])
    assert run.status.notes.count == 1 and run.status.notes.message == "Saved"
    run.remember([{"label": "Team size", "value": "Three"}], [])
    assert run.status.notes.count == 2 and not run.status.notes.missing and not run.status.notes.message
    forms._close_site(run)
    assert not run.status.notes and not run.checked and not run.missing


def test_founder_controls_each_page_and_exact_answers(forms, monkeypatch, tmp_path):
    from app.api import desktop_documents
    from desktop_runtime.cu_browser.chrome import CHROME_BIN
    if not Path(CHROME_BIN).exists():
        pytest.skip("Requires installed Chrome")
    pw = pytest.importorskip("playwright.async_api")
    requests, calls, documents = [], [], []
    monkeypatch.setenv("COMPANY_OS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(desktop_documents, "_mac", lambda: True)

    def readback(app, path):
        assert app == "TextEdit" and path.parent == tmp_path / "Desktop drafts"
        assert path.stat().st_mode & 0o077 == 0
        documents.append(path)
        return True

    monkeypatch.setattr(desktop_documents, "open_document", readback)

    async def intercept(route):
        requests.append(route.request.url)
        await route.fulfill(status=200, content_type="text/html", body=FORM)

    async def plan(w, v, facts, fields, image=None):
        assert (w, v, facts) == ("workspace", "venture", FACTS)
        assert image is None
        calls.append([field["label"] for field in fields])
        return forms.Plan(answers=[
            forms.Choice(index=f["index"], value="MapWeave" if f["label"] == "Company name" else "Checks trail maps",
                         evidence=FACTS) for f in fields if f["label"] != "Team size"])

    monkeypatch.setattr(forms, "_plan", plan)
    original = pw.Browser.new_page
    launch = pw.BrowserType.launch
    pages = []

    async def local_chrome(self, **kwargs):
        return await launch(self, **{**kwargs, "headless": True})

    async def page(self, **kwargs):
        p = await original(self, **kwargs)
        await p.route("**/*", intercept)
        pages.append(p)
        return p

    monkeypatch.setattr(pw.BrowserType, "launch", local_chrome)
    monkeypatch.setattr(pw.Browser, "new_page", page)

    async def check():
        opening = await forms.start("venture", forms.Request(on_site=True, url=URL, facts=FACTS))
        assert opening.site == "https://forms.example.org"
        run = forms._runs["venture"]
        args = ("venture", opening.id)

        def pick(status, *numbers):
            return forms.Selection(review_id=status.review_id, selected=list(numbers))

        try:
            await asyncio.wait_for(run.prepared.wait(), 25)
            state = await forms.current("venture")
            assert state.state == "waiting", state.message
            assert "closes after 30 minutes" in state.message
            assert not requests and not calls
            p = pages[0]
            assert "closes after 30 minutes" in await p.locator("body").inner_text()
            await p.get_by_role("link").click()
            assert requests == [URL]
            with pytest.raises(HTTPException) as other:
                await forms.inspect_form("other", opening.id)
            assert other.value.status_code == 404
            await p.set_content('<form><label>Sign in<input type="password"></label><label>Company<input></label></form>')
            login = await forms.inspect_form(*args)
            assert login.state == "waiting" and "sign-in" in login.message
            await p.set_content('<form><label>Company<input value="My own answer"></label></form>')
            complete = await forms.inspect_form(*args)
            assert complete.state == "waiting" and "No blank public text fields" in complete.message
            assert "My own answer" not in complete.model_dump_json() and not calls
            await p.goto("https://other.example.org/apply")
            assert (await forms.inspect_form(*args)).state == "waiting"
            await p.goto(URL)
            scan = await forms.inspect_form(*args)
            assert scan.state == "questions" and scan.facts == FACTS
            assert scan.questions == ["Company name", "What do you do?", "Team size"]
            assert "non-public" not in scan.model_dump_json() and not calls
            for invalid in ([9], [1, 1]):
                with pytest.raises(HTTPException):
                    await forms.draft_answers(*args, pick(scan, *invalid))
            choice = pick(scan, 0, 1)
            review = await forms.draft_answers(*args, choice)
            assert calls == [["Company name", "What do you do?"]]
            assert review.state == "review" and len(review.answers) == 2 and review.review_id != choice.review_id
            assert not await p.locator("#name").input_value()
            with pytest.raises(HTTPException):
                await forms.fill_answers(*args, choice)
            approved = pick(review, 0)
            await p.locator("#name").fill("My correction")
            assert (await forms.fill_answers(*args, approved)).state == "waiting"
            assert await p.locator("#name").input_value() == "My correction"

            await p.goto(URL)
            scan = await forms.inspect_form(*args)
            review = await forms.draft_answers(*args, pick(scan, 0, 1))
            await p.reload()
            assert (await forms.fill_answers(*args, pick(review, 0, 1))).state == "waiting"
            assert not await p.locator("#name").input_value()

            scan = await forms.inspect_form(*args)
            review = await forms.draft_answers(*args, pick(scan, 0, 1, 2))
            consent = pick(review, 0)
            done = await forms.fill_answers(*args, consent)
            assert done.state == "ready" and [a["label"] for a in done.answers] == ["Company name"]
            assert done.notes.count == 1 and done.notes.missing == 1
            first = forms.Review(review_id=done.notes.review_id)
            assert await p.locator("#name").input_value() == "MapWeave"
            assert not await p.locator("#offer").input_value()
            with pytest.raises(HTTPException):
                await forms.fill_answers(*args, consent)
            assert len(requests) == 5

            await p.goto(URL + "/second")
            scan = await forms.inspect_form(*args)
            assert scan.state == "questions" and not scan.answers
            review = await forms.draft_answers(*args, pick(scan, 0, 1))
            await p.locator("#name").evaluate("""node => node.addEventListener('input', () => {
              document.querySelector('#offer').value = 'Already updated';
            })""")
            partial = await forms.fill_answers(*args, pick(review, 0, 1))
            assert partial.state == "waiting" and "may" in partial.message
            assert await p.locator("#offer").input_value() == "Already updated"
            assert len(requests) == 6 and len(calls) == 4
            assert partial.notes == done.notes and not documents

            await p.set_content('<form><label>Product description<textarea></textarea></label></form>')
            second = await forms.inspect_form(*args)
            review = await forms.draft_answers(*args, pick(second, 0))
            ready = await forms.fill_answers(*args, pick(review, 0))
            assert (ready.notes.count, ready.notes.missing) == (2, 1)
            with pytest.raises(HTTPException) as stale:
                await forms.save_answers(*args, first)
            assert stale.value.status_code == 409 and not documents
            choice = forms.Review(review_id=ready.notes.review_id)
            saved = await forms.save_answers(*args, choice)
            assert len(documents) == 1
            path = documents[0]
            assert path.name in saved.notes.message and "checked" in saved.notes.message.lower()
            assert (await forms.save_answers(*args, choice)).notes == saved.notes
            text = path.read_text()
            for expected in ("Company name", "MapWeave", "Product description", "Checks trail maps",
                             "Team size", "Needs your input", "nothing submitted"):
                assert expected.lower() in text.lower()
            for excluded in ("What do you do?", "non-public", "Owner email", "Already updated", FACTS, URL):
                assert excluded not in text
            assert len(documents) == 1 and len(requests) == 6 and len(calls) == 5
        finally:
            closed = await forms.stop(*args)
            assert closed.state == "closed" and not closed.answers and not closed.questions
            assert FACTS not in closed.model_dump_json()
        assert p.is_closed()
        assert not closed.notes
        with pytest.raises(HTTPException):
            await forms.save_answers(*args, choice)
        assert len(documents) == 1

    asyncio.run(check())
