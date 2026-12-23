"""Private founder chat, user-provided form addresses and private login handoff."""
import asyncio
from pathlib import Path

import pytest

from tests.company_os_harness import load_company_os_app
from tests.unit.product.test_computer_use_jobs import _client


def test_chat_opens_only_explicit_form_copies_and_keeps_answers_copyable(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app.api import browser_draft

    venture = client.post("/ventures", json={"raw_idea": "Help teams triage invoices", "start": False}).json()
    path = f"/ventures/{venture['id']}/chat"
    conversation = client.post(path + "/conversations", json={"idempotency_key": "visible-forms"}).json()
    opened = []
    copy = "We flag duplicate invoices."

    async def open_copy(run, body, workspace, vid):
        assert workspace == venture["workspace_id"] and vid == venture["id"]
        opened.append(body)
        if body.url.endswith("/login"):
            run.needs_sign_in = True
            run.status.state = "failed"
            run.status.message = "Sign in privately in your own browser."
        else:
            run.status.state = "ready"
            run.status.message = "Checked 1 field in an offline copy. Nothing was submitted."
            run.status.answers = [{"label": "What do you do?", "value": copy, "evidence": copy}]
            run.status.skipped = ["Annual revenue"]
        run.prepared.set()

    monkeypatch.setattr(browser_draft, "_run", open_copy)

    def send(message, key):
        payload = {"message": message, "conversation_id": conversation["id"], "idempotency_key": key}
        result = client.post(path, json=payload)
        assert result.status_code == 200, result.text
        return result.json()

    application = f"Fill the application at https://example.org/apply. Facts: {copy}"
    for _ in range(2):
        result = send(application, "application-copy")
        answer = result["body_md"]
        assert "offline copy" in answer and "Annual revenue" in answer
        assert "```text\n" + copy + "\n```" in answer
    assert len(opened) == 1 and opened[0].url == "https://example.org/apply"
    assert opened[0].facts == copy and opened[0].questions == []
    send(f"Fill the form in Chrome. Questions: What do you do? Annual revenue?\nFacts: {copy}", "provided-questions")
    assert len(opened) == 2 and not opened[1].url and opened[1].questions == ["What do you do?", "Annual revenue?"]
    handoff = send(application.replace("apply", "login"), "private-handoff")
    assert handoff["actions"][0]["href"] == "https://example.org/login"
    assert "privately" in handoff["body_md"] and copy not in handoff["body_md"]
    assert "https" in send(application.replace("apply", "apply?private=yes"), "with-query")["body_md"].lower()
    send("Fill the form in Chrome. Don't open Chrome. Facts: test facts", "no-browser")
    client.post(path + "/stop", json={"conversation_id": conversation["id"], "nonce": "cancel-check"})
    assert "stop" in send(application, "cancel-check")["body_md"].lower()
    assert len(opened) == 3


def test_public_login_handoff_skips_the_model_and_the_screenshot(monkeypatch):
    load_company_os_app()
    from app.api import browser_draft as form
    from app.gtm import scrapy_leads
    from desktop_runtime.cu_browser.chrome import CHROME_BIN

    if not Path(CHROME_BIN).exists():
        pytest.skip("Requires installed Chrome")
    async_playwright = pytest.importorskip("playwright.async_api").async_playwright
    gate = """<form><h2>Sign in</h2><label>Your email <input type="email"></label>
       <label>Password <input type="password"></label><button>Continue</button></form>"""
    monkeypatch.setattr(scrapy_leads, "_fetch", lambda _: gate)
    monkeypatch.setattr(form, "_plan", lambda *args: pytest.fail("No model on sign-in screens"))

    async def check():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True)
            try:
                page = await browser.new_page(offline=True, java_script_enabled=False)
                screenshot = page.screenshot
                monkeypatch.setattr(page, "screenshot", lambda **options: pytest.fail("No sign-in screenshot"))
                body = form.Request(facts="A private trial.", url="https://example.org/apply")
                run = form.Run()
                with pytest.raises(form.DraftError, match="privately"):
                    await form._fill(page, run, body, "workspace", "venture")
                assert run.needs_sign_in and not run.status.answers
                assert not await page.locator("input[type=password]").count()
                monkeypatch.setattr(scrapy_leads, "_fetch", lambda _: "<button>Sign in with Google</button>")
                with pytest.raises(form.DraftError, match="privately"):
                    await form._fill(page, form.Run(), body, "workspace", "venture")

                async def capture(**options):
                    assert await page.locator("form").evaluate("el => el.inert")
                    return await screenshot(**options)

                async def answer(workspace, venture, facts, fields, image):
                    assert image and len(fields) == 1
                    return form.Plan(answers=[form.Choice(index=0, value=facts, evidence=facts)])

                monkeypatch.setattr(page, "screenshot", capture)
                monkeypatch.setattr(form, "_plan", answer)
                copy = form.Run()
                await form._fill(page, copy, form.Request(facts="A private trial.", questions=["Your product?"]),
                                 "workspace", "venture")
                assert copy.status.filled == ["Your product?"]
                assert not await page.locator("form").evaluate("el => el.inert")
            finally:
                await browser.close()
    asyncio.run(check())
