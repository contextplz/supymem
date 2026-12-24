import io
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from tests.unit.chat import test_build_routing

venture = test_build_routing.venture


def test_local_founder_can_build_reopen_and_export_without_a_coding_subscription(venture, monkeypatch):
    from app.credits import metered

    client, vid, wid = venture
    base = f"/ventures/{vid}/model-apps"
    calls = []
    async def model(messages, **options):
        assert options["purpose"] == "build.model" and options["workspace_id"] == wid
        calls.append(messages)
        source = {"title": "Invoice check", "html": '<input id="n"><button id="run">Calculate</button><output id="result"></output>',
                  "css": "button {color: blue}", "javascript": 'document.querySelector("#run").onclick=()=>{document.querySelector("#result").value=Number(document.querySelector("#n").value)*2}'}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(source)))])
    monkeypatch.setattr(metered, "llm", model)
    assert client.get(base).json() == []
    assert client.post(base, json={"prompt": " "}).status_code == 422
    result = client.post(base, json={"prompt": "Build an invoice calculator."})
    assert result.status_code == 200, result.text[:300]
    assert client.get(base).json() == [result.json()]
    path = base + "/" + result.json()["id"] + ".zip"
    assert client.get(path.replace(vid, "missing")).status_code == 404
    with ZipFile(io.BytesIO(client.get(path).content)) as bundle:
        assert sorted(bundle.namelist()) == ["README.txt", "index.html", "server.py"]
        assert b"Calculate" in bundle.read("index.html")
        assert b"Cloudflare Pages" in bundle.read("README.txt")
        compile(bundle.read("server.py"), "server.py", "exec")
    assert len(calls) == 1


def test_local_revise_keeps_original_and_limits_the_revision_to_a_saved_app(venture, monkeypatch):
    from app.credits import metered

    client, vid, _ = venture
    base = f"/ventures/{vid}/model-apps"
    original = {"title": "Setup check", "html": "<p>Old path</p>", "css": "", "javascript": "const oldPath = '/start'"}
    calls = []

    async def model(messages, **options):
        calls.append(json.loads(messages[-1]["content"]))
        revision = {**original, "html": "<p>New path</p>"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(
            original if len(calls) == 1 else revision)))])

    monkeypatch.setattr(metered, "llm", model)
    first = client.post(base, json={"prompt": "Build a quickstart checker."}).json()
    assert client.post(base, json={"prompt": "Fix the path", "revise_id": "doc_missing"}).status_code == 404
    result = client.post(base, json={"prompt": "Fix the path", "revise_id": first["id"]})
    assert result.status_code == 200, result.text[:200]
    assert len(calls) == 2 and calls[1]["previous"] == original and "previous" not in calls[0]
    assert result.json()["id"] != first["id"]
    for app, expected in ((first, b"Old path"), (result.json(), b"New path")):
        with ZipFile(io.BytesIO(client.get(base + "/" + app["id"] + ".zip").content)) as bundle:
            assert expected in bundle.read("index.html")
    assert client.get(base).json() == [result.json(), first]


@pytest.fixture
def preview_browser():
    from tests.company_os_harness import load_company_os_app

    load_company_os_app()
    from desktop_runtime.cu_browser.chrome import CHROME_BIN

    with pytest.importorskip("playwright.sync_api").sync_playwright() as pw:
        if Path(CHROME_BIN).exists():
            browser = pw.chromium.launch(channel="chrome", chromium_sandbox=True)
        elif Path(pw.firefox.executable_path).exists():
            browser = pw.firefox.launch()
        else:
            pytest.skip("Needs the desktop browser or the CI renderer")
        yield browser
        browser.close()


def test_desktop_preview_persists_after_a_clean_restart_and_keeps_projects_apart(tmp_path, preview_browser):
    from app.api.model_apps import Source, _document
    from app.ventures.preview_server import Preview

    app = Source(title="Incidents", html="<input><button>Report</button><output></output>", css="",
        javascript="""const summary = document.querySelector('output');
        summary.textContent = window.project.state?.last || 'Empty';
        document.querySelector('button').onclick = () => {
          const last = document.querySelector('input').value;
          window.project.save({last});
          summary.textContent = last;
        };""")
    saved = "Stale endpoint /v1/init & 'renew'"
    for name, expected in (("one", "Empty"), ("two", "Empty"), ("one", saved)):
        with Preview(_document(app), tmp_path / (name + ".sqlite3")) as preview:
            page = preview_browser.new_page()
            page.goto(preview.url)
            frame = page.frame_locator('iframe[title="App"]')
            assert frame.locator("output").text_content(timeout=3500) == expected
            if name == "one" and expected == "Empty":
                stale = preview_browser.new_page()
                stale.goto(preview.url)
                frame.locator("input").fill(saved)
                frame.get_by_role("button").click()
                page.get_by_text("Saved on this computer").wait_for(timeout=3500)
                stale.frame_locator("iframe").get_by_role("button").click()
                stale.get_by_text("Another window", exact=False).wait_for(timeout=3500)
                stale.close()
            page.close()


def test_saved_means_the_last_edit_has_reached_disk(tmp_path, preview_browser):
    from app.ventures.browser_page import render
    from app.ventures.preview_server import Preview

    page_html = render("Ledger", "<button>Check</button><output></output>", "", """
        document.querySelector('output').value = window.project.state?.total ?? 'empty';
        document.querySelector('button').onclick = () => {
          for (let total = 1; total <= 50; total++) window.project.save({total});
        };
    """, "ledger")
    with Preview(page_html, tmp_path / "ledger.db") as preview:
        page = preview_browser.new_page()
        page.set_default_timeout(5000)
        page.goto(preview.url)
        # Hold each POST until the test releases it, independently of disk speed.
        page.evaluate("""() => {
          const send = window.fetch.bind(window);
          const counts = document.body.dataset;
          let edits = 0;
          window.saves = [];
          addEventListener("message", e => { if (e.data.save) counts.edits = ++edits });
          window.fetch = (url, init) => new Promise(done => {
            counts.writes = saves.push({data:JSON.parse(init.body), write:()=>done(send(url, init))});
          });
        }""")
        frame = page.frame_locator("iframe")
        frame.get_by_role("button").click()
        page.locator('body[data-edits="50"][data-writes="1"]').wait_for(state="attached")
        page.evaluate("saves[0].write()")
        page.locator('body[data-writes="2"]').wait_for(state="attached")
        assert page.get_by_role("status").text_content() == "Saving…"
        assert page.evaluate("saves[1].data") == {"total": 50}
        page.evaluate("saves[1].write()")
        page.get_by_text("Saved on this computer").wait_for()
        page.reload()
        assert frame.locator("output").text_content() == "50"


def test_local_chat_uses_founder_model_when_no_tool_is_connected(venture, monkeypatch):
    from app.credits import metered
    from desktop_runtime import agent_status
    client, vid, _ = venture
    monkeypatch.setattr(agent_status, "statuses", lambda **kwargs: [])
    async def model(messages, **opts):
        assert opts["purpose"] == "build.model"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(
            {"title": "Invoice check", "html": "<button>Calculate</button>", "css": "", "javascript": "let n=1;"})))])
    monkeypatch.setattr(metered, "llm", model)
    reply = client.post(f"/ventures/{vid}/chat", json={"message": "Build an app to check invoices for duplicate charges."})
    assert reply.status_code == 200, reply.text[:180]
    assert client.get(f"/ventures/{vid}/model-apps").json(), reply.text[:300]


def test_unverified_example_shows_the_failed_check_in_chat(venture, monkeypatch):
    from app.api import model_apps
    client, vid, _ = venture

    async def build(*args, **kwargs):
        return {"check": {"verified": False, "message": "I couldn’t verify “2 tickets”. New text on screen: 1 ticket."}}

    monkeypatch.setattr(model_apps, "_build", build)
    reply = client.post(f"/ventures/{vid}/chat", json={"message": "Use my model to build an app that groups tickets."})
    assert reply.status_code == 200, reply.text[:180]
    assert "2 tickets" in reply.json()["body_md"] and "1 ticket" in reply.json()["body_md"]


def test_chat_preserves_the_amount_seen_in_a_private_build_check(venture, monkeypatch):
    from app.api import model_apps

    client, vid, _ = venture
    observed = "Verified the new result “$75.00” in a fresh offline copy."

    async def build(*args, **kwargs):
        return {"check": {"verified": True, "message": observed}}

    monkeypatch.setattr(model_apps, "_build", build)
    path = f"/ventures/{vid}/chat"
    reply = client.post(path, json={"message": "Use my model to build an app to calculate rerun costs."})
    assert observed in reply.json()["body_md"]
    assert any(observed in row["body_md"] for row in client.get(path).json()["items"])


def test_local_chat_can_choose_the_model_and_revise_without_using_another_tool(venture, monkeypatch):
    from app.core import local_capabilities
    from app.credits import metered

    client, vid, _ = venture
    calls = []
    original = local_capabilities.capability

    def capability(name, *args, **kwargs):
        if name == "build_with_my_tool":
            return {"state": "ready", "name": name}
        return original(name, *args, **kwargs)

    async def model(messages, **opts):
        assert opts["purpose"] == "build.model"
        calls.append(json.loads(messages[-1]["content"]))
        app = {"title": "API checks", "html": "<button>Check</button>", "css": "", "javascript": "const path='/docs'"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(app)))])

    monkeypatch.setattr(local_capabilities, "capability", capability)
    monkeypatch.setattr(metered, "llm", model)
    for text in ("Use my model to build an app that checks API docs.", "Revise my latest app to export a CSV."):
        reply = client.post(f"/ventures/{vid}/chat", json={"message": text})
        assert reply.status_code == 200 and "Open my latest app" in reply.text, reply.text[:500]
    assert len(calls) == 2 and calls[-1]["previous"]["title"] == "API checks"
    assert len(client.get(f"/ventures/{vid}/model-apps").json()) == 2


def test_local_founder_without_coding_tools_uses_the_model_even_if_a_cli_is_ready(venture, monkeypatch):
    from app import coding_agents_consent
    from app.chat import execute
    from app.chat.product_build_request import (
        local_product_provider,
        model_build_request,
    )
    from app.credits import metered
    from desktop_runtime import agent_status
    from fastapi import HTTPException

    client, vid, _ = venture
    requests = []

    async def model(messages, **options):
        requests.append(options["purpose"])
        app = {"title": "Overdue", "html": "<button>Check</button>", "css": "", "javascript": "void 0;"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(app)))])

    monkeypatch.setattr(metered, "llm", model)
    monkeypatch.setattr(coding_agents_consent, "consents", lambda actor: {"codex": True, "cursor": True})
    monkeypatch.setattr(agent_status, "statuses", lambda: [
        {"name": name, "installed": True, "signed_in": True, "available": True, "subscription_login": True}
        for name in ("codex", "cursor")])
    monkeypatch.setattr(execute, "_start_tool_build", lambda *_: requests.append("unexpected CLI"))
    for text in (
        "Build a private app to flag overdue invoices without Codex.",
        "Use my model to build an app to check invoices. I don't have Claude Code or Codex.",
        "I don’t have a coding subscription. Build an app to flag duplicate invoices.",
        (
            "Build a private app to check invoices without Codex, Claude Code, or Cursor. "
            "Show unpaid bills past the due date and keep my last good check when I reopen it. No email or publishing."
        ),
        "Use my model to build a stock app that shows the margin when I enter a price.",
    ):
        assert local_product_provider(text, "owner") is None
        result = client.post(f"/ventures/{vid}/chat", json={"message": text})
        assert result.status_code == 200 and "Open my latest app" in result.text, result.text[:450]
    assert requests == ["build.model"] * 5
    assert local_product_provider("Build an app with Cursor instead of Codex.", "owner") == "cursor"
    for later in ("Without Codex, build an app tomorrow.", "Build an app with my model when I approve.",
                  "Build an app with my model when I reopen it.",
                  "Build an app with my model to save records only when I type yes.",
                  "Build an app with my model that saves notes when I type. Wait until I approve."):
        assert model_build_request(later) is None
    for text in ("Use Codex to build the app without Codex.", "Build a landing page without Cursor."):
        with pytest.raises(HTTPException) as exc:
            local_product_provider(text, "owner")
        assert exc.value.detail["code"] == "build_tool_choice_required"


def test_local_app_edits_keep_the_current_source_even_without_a_coding_subscription(venture, monkeypatch):
    from app.credits import metered

    client, vid, _ = venture
    versions = []

    async def build(messages, **kwargs):
        assert kwargs["purpose"] == "build.model"
        versions.append(json.loads(messages[-1]["content"]).get("previous"))
        app = {"title": f"Queue {len(versions)}", "html": "<button>Group</button>", "css": "", "javascript": "void 0;"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(app)))])

    monkeypatch.setattr(metered, "llm", build)
    base = f"/ventures/{vid}"
    for text in ("Use my model to build an app for support queues.", "Update my app to add CSV export.",
                 "Fix my app so blank rows are skipped.", "Add sorting to the app."):
        response = client.post(base + "/chat", json={"message": text})
        assert response.status_code == 200 and "Open my latest app" in response.text, response.text[:440]
    assert [item and item["title"] for item in versions] == [None, "Queue 1", "Queue 2", "Queue 3"]
    history = client.get(base + "/model-apps").json()
    assert len(history) == 4
    assert [app.get("previous") for app in history[:-1]] == [app["id"] for app in history[1:]]


def test_local_chat_never_uses_an_old_idea_app_after_a_pivot(venture, monkeypatch):
    from app.api import model_apps
    from app.credits import metered
    from app.db.models import Venture
    from app.state import db
    from app.ventures.current_idea import current_revision

    from tests.company_os_harness import append_idea_revision
    from tests.unit.test_autonomous_experiments import confirm_saved_idea

    client, vid, _ = venture
    base = f"/ventures/{vid}"
    calls = []

    async def build(*args, **kwargs):
        calls.append("build")
        app = {"title": "Timecard", "html": "<button>Clock</button>", "css": "", "javascript": "void 0;"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(app)))])

    monkeypatch.setattr(metered, "llm", build)
    monkeypatch.setattr(model_apps, "open_preview", lambda *_: calls.append("preview"))
    confirm_saved_idea(vid)
    assert client.post(base + "/model-apps", json={"prompt": "Build a timecard app."}).status_code == 200
    history = client.get(base + "/model-apps").json()
    with db()() as session:
        rid = current_revision(session.get(Venture, vid), session).id
        append_idea_revision(session, rid, structured=json.dumps({"offer": "Validate invoices", "customer": "accountants"}))
        session.commit()
    for text in ("Open my latest app", "Test my app", "Update my latest app to add sorting.", "Update my app to add sorting."):
        response = client.post(base + "/chat", json={"message": text})
        assert response.status_code == 200 and "current idea" in response.json()["body_md"], response.text[:440]
    assert calls == ["build"]
    assert client.get(base + "/model-apps").json() == [{**history[0], "archived_idea": True}]
    assert client.post(base + "/model-apps", json={"prompt": "Add sorting.", "revise_id": history[0]["id"]}).status_code == 409
    assert calls == ["build"]


def test_local_model_requests_require_a_clear_target_and_permission(monkeypatch):
    from tests.company_os_harness import load_company_os_app
    load_company_os_app()
    monkeypatch.setenv("SUPYMEM_MODE", "local")
    from app.chat.product_build_request import model_build_request
    for text in ("Maybe revise my latest app", "Don't revise my latest app.", "Use my model to build the app later",
                 "Build with my model and Codex", "Update the existing repo", "How do I revise my latest app?",
                 'He asked me to "Revise my latest app to export a CSV."', "Use my model to describe my app."):
        assert model_build_request(text) is None
    assert model_build_request("Update my browser app to sort by revenue.") == "revise"
    assert model_build_request("Build an app with my model to compare invoices.") == "new"
    assert model_build_request("Build an app with my model to estimate repo activity from sample data.") == "new"
    assert model_build_request("Build a private app with my model to compare source files pasted by users.") == "new"
    assert model_build_request("Update my app to download refunds.json.") == "revise"
    assert model_build_request("Use my model to edit src/billing.py.") == "project"
    assert model_build_request("Use my model to build an app from my existing GitHub repository.") == "project"
    for text in ("Update my app in the existing repository.", "Add CSV to the app with Cursor.",
                 "Fix my app in production.", "Update my app later.", "Please don’t edit the app.",
                 "Here’s a quote: “Fix my app”.", "Update my app, but do not start yet."):
        assert model_build_request(text) is None


def test_status_choices_are_not_instructions_to_defer_building(monkeypatch):
    from tests.company_os_harness import load_company_os_app
    load_company_os_app()
    monkeypatch.setenv("SUPYMEM_MODE", "local")
    from app.chat.product_build_request import (
        is_product_build_request,
        model_build_request,
    )
    from app.idea.agent import private_app_allowed

    trial = "Proposed private test: Check three mock deadlines. Stop if the labels differ."
    for labels in ("Mark it Missed, Due within 14 days (including today), or Later.",
                   "Classify tasks as Today, Tomorrow or Later."):
        brief = "Build a private app with my model. " + labels + " Store the last result."
        assert private_app_allowed(trial, [brief])
        assert model_build_request(brief) == "new" and is_product_build_request(brief)
        for limit in ("Build it later.", "Do not start yet.", "Wait until tomorrow."):
            assert not private_app_allowed(trial, [brief + " " + limit])
            assert model_build_request(brief + " " + limit) is None
    for request in ("Build an app with my model now or later.", "Build my app with my model tomorrow or later.",
                    "Build an app with my model. Label the entries A, B or C, but run it later."):
        assert not is_product_build_request(request)
        assert model_build_request(request) is None


def test_local_project_request_never_buys_a_replacement_demo(venture, monkeypatch):
    from app.chat import execute
    from app.core import local_capabilities
    from app.credits import metered

    client, vid, _ = venture
    base = f"/ventures/{vid}"
    calls = []

    async def model(messages, **options):
        calls.append(json.loads(messages[-1]["content"]))
        app = {"title": "Refunds", "html": "<button>Calculate</button>", "css": "", "javascript": "void 0;"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(app)))])

    monkeypatch.setattr(metered, "llm", model)
    monkeypatch.setattr(execute, "_start_tool_build", lambda *_: calls.append("wrong tool"))
    original = local_capabilities.capability
    for state, prompt in (
        ("needs_setup", "Build our app from the existing repository using my model."),
        ("ready", "Use my model to build our app in the existing repo."),
        ("needs_setup", "Build my app from my codebase."),
        ("needs_setup", "Update invoices.py to handle refunds."),
    ):
        def capability(name, *args, current=state, **kwargs):
            if name == "build_with_my_tool":
                return {"state": current, "name": name, "next_step": "Connect a tool."}
            return original(name, *args, **kwargs)
        monkeypatch.setattr(local_capabilities, "capability", capability)
        reply = client.post(base + "/chat", json={"message": prompt})
        assert reply.status_code == 200, reply.text[:300]
        assert not calls
        assert "result folder" in reply.json()["body_md"].lower() and "separate" in reply.json()["body_md"]
        direct = client.post(base + "/model-apps", json={"prompt": prompt})
        assert direct.status_code == 409 and "result folder" in direct.json()["detail"].lower()
        assert not calls and client.get(base + "/model-apps").json() == []

    prompt = "Build a separate prototype with my model to calculate refunds."
    reply = client.post(base + "/chat", json={"message": prompt})
    assert reply.status_code == 200 and len(calls) == 1
    app, = client.get(base + "/model-apps").json()
    edit = client.post(base + "/model-apps", json={"prompt": "Fix billing.py in my project folder.", "revise_id": app["id"]})
    assert edit.status_code == 409 and len(calls) == 1
    export = client.post(base + "/model-apps", json={"prompt": "Add a download called refunds.json.", "revise_id": app["id"]})
    assert export.status_code == 200 and len(calls) == 2


def test_local_chat_follows_its_project_across_new_builds_and_background_revisions(venture, monkeypatch):
    from app.api import model_apps
    from app.tenancy import bind
    from app.ventures import desktop

    from tests.company_os_harness import founder_chat

    client, vid, wid = venture
    base = f"/ventures/{vid}"
    spoken = []
    monkeypatch.setattr(model_apps, "open_preview", lambda _, key: spoken.append(key))
    catalog = client.get(base + "/chat/conversations").json()

    def chat(key):
        created = client.post(base + "/chat/conversations", json={"idempotency_key": "project-" + key})
        assert created.status_code == 200, created.text
        return created.json()["id"]

    def send(cid, message="Open my app"):
        result = client.post(base + "/chat", json={"message": message, "conversation_id": cid})
        assert result.status_code == 200
        return result.json()["body_md"]

    first, second, third = (chat(name) for name in ("inventory", "pricing", "new-topic"))
    with founder_chat({**catalog, "default_conversation_id": first}):
        origin = desktop.save_browser_app(vid, "Inventory", "{}")
    with founder_chat({**catalog, "default_conversation_id": second}):
        pricing = desktop.save_browser_app(vid, "Pricing", "{}")
    with bind(workspace_id=wid, venture_id=vid, actor=catalog["actor_id"]):
        later = desktop.save_browser_app(vid, "Inventory 2", "{}", previous=origin["id"])
    assert "Inventory 2" in send(first)
    assert "Pricing" in send(second)
    assert "several" in send(third)
    assert "Inventory 2" in send(third, "Open my latest app")
    assert spoken == [later["id"], pricing["id"], later["id"]]


def test_local_founder_test_blocks_pilot_despite_passing_generated_example(venture, monkeypatch):
    from app.api import app_walkthrough
    from app.chat import build_moves
    from app.ventures import desktop

    from tests.company_os_harness import founder_chat
    from tests.unit.test_autonomous_experiments import confirm_saved_idea

    client, vid, _ = venture
    confirm_saved_idea(vid)
    base = f"/ventures/{vid}"
    catalog = client.get(base + "/chat/conversations").json()
    other_chat = client.post(base + "/chat/conversations", json={"idempotency_key": "different-product"}).json()["id"]
    scenario = "Test my app with a nonprofit plan. Expected: 3 additional seats"
    source = {"title": "Seating", "html": "<button>Seats</button>", "css": "", "javascript": "void 0;"}
    with founder_chat(catalog):
        original = desktop.save_browser_app(vid, "Seating", json.dumps(source), check={"verified": True})

    async def exercise(*args, **kwargs):
        return app_walkthrough.Walkthrough(verified=passed, message="A nonprofit plan for 3 additional seats.",
                                          steps=["Clicked Seats"], expected="3 additional seats")

    monkeypatch.setattr(app_walkthrough, "walkthrough", exercise)
    for passed in [False, True]:
        result = client.post(base + "/chat", json={"message": scenario})
        assert result.status_code == 200 and "nonprofit plan" in result.json()["body_md"], result.text[:400]
        [receipt] = client.get(base + "/model-apps").json()
        assert receipt["check"] == original["check"] and receipt["founder_check"]["verified"] is passed
        assert "nonprofit" not in json.dumps(receipt)
        with founder_chat(catalog):
            move = build_moves.recommendation(vid, {"idea": {"confirmed": True}})
        assert (move["title"] == "Review pilot") is passed, move
        assert ("#pilot" in move["href"]) is passed
        assert "Seating" in move["why"]
        with founder_chat({**catalog, "default_conversation_id": other_chat}):
            assert build_moves.recommendation(vid, {"idea": {"confirmed": True}}) is None


def test_local_build_checks_the_claim_in_a_clean_browser_without_another_model_call(venture, monkeypatch):
    from app.credits import metered
    from desktop_runtime.cu_browser.chrome import CHROME_BIN

    if not Path(CHROME_BIN).is_file():
        pytest.skip("Needs Google Chrome")
    pytest.importorskip("playwright.async_api")
    client, vid, _ = venture
    base = f"/ventures/{vid}/model-apps"
    calls = []

    async def model(messages, **opts):
        calls.append(opts["purpose"])
        app = {"title": "Monthly usage", "html": "<form><label>Seats<input></label><button>Total</button></form><output></output>",
               "css": "", "javascript": """document.querySelector("form").onsubmit=(event)=>{
                 event.preventDefault();
                 const n=+document.querySelector("input").value;
                 document.querySelector("output").textContent="$"+(n*25);
                 window.project.save({seats:n});
               }""",
               "test": {"steps": [{"action": "fill", "index": 0, "value": "4"},
                                  {"action": "click", "index": 1, "value": ""}],
                        "expected": "$100" if len(calls) == 1 else "$1,000"}}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(app)))])

    monkeypatch.setattr(metered, "llm", model)
    for expected in (True, False):
        result = client.post(base, json={"prompt": "Build a usage fee calculator."})
        assert result.status_code == 200, result.text[:200]
        check = result.json()["check"]
        assert check["verified"] is expected, check
        assert check["steps"] == ["Entered 4 in Seats", "Clicked Total"]
        assert client.get(base).json()[0] == result.json()
        replay = client.post(f"{base}/{result.json()['id']}/check")
        assert replay.status_code == 200, replay.text[:150]
        assert replay.json() == result.json()
        assert client.get(base).json()[0] == result.json()
    assert client.post(base + "/doc_missing/check").status_code == 404
    assert calls == ["build.model", "build.model"]


def test_local_recheck_updates_only_the_result_and_preserves_evidence_and_version(venture, monkeypatch):
    from app.api import app_walkthrough, model_apps
    from app.credits import metered
    from app.db.models import Workspace
    from app.state import db
    from app.tenancy import bind
    from app.ventures import desktop

    client, vid, wid = venture

    def unexpected(*args, **kwargs):
        raise AssertionError("Replay must not use a paid call")

    monkeypatch.setattr(metered, "llm", unexpected)
    source = model_apps.Source(title="Test", html="<button>Go</button>", css="", javascript="void 0;")
    with db()() as session:
        actor = session.get(Workspace, wid).owner_id
    with bind(workspace_id=wid, venture_id=vid, actor=actor):
        first = desktop.save_browser_app(vid, source.title, source.model_dump_json())
    base = f"/ventures/{vid}/model-apps/"
    assert client.post(base + first["id"] + "/check").status_code == 409
    source.test = model_apps.Plan(steps=[model_apps.Move(action="click", index=0, value="")], expected="Done")
    raw = source.model_dump_json()
    with bind(workspace_id=wid, venture_id=vid, actor=actor):
        version = desktop.save_browser_app(vid, source.title, raw, check={"verified": False},
                                           previous=first["id"], request_id="example-run")

    async def replay(app, goal, **opts):
        assert app == source and opts["script"] == source.test
        return app_walkthrough.Walkthrough(verified=True, expected="Done", steps=["Clicked Go"], message="Verified.")

    monkeypatch.setattr(app_walkthrough, "walkthrough", replay)
    result = client.post(base + version["id"] + "/check")
    assert result.status_code == 200 and result.json()["check"]["verified"] is True
    with bind(workspace_id=wid, venture_id=vid, actor=actor):
        assert desktop.browser_apps(vid) == [result.json(), first]
        assert desktop.browser_source(vid, version["id"]) == raw
        assert desktop.saved_build(vid, "example-run") == result.json()
    assert result.json()["previous"] == first["id"]


def test_local_export_runs_offline_in_chrome(tmp_path):
    from tests.company_os_harness import load_company_os_app
    load_company_os_app()
    from app.api.model_apps import Source, _document
    from desktop_runtime.cu_browser.chrome import CHROME_BIN
    if not Path(CHROME_BIN).exists():
        pytest.skip("Requires Google Chrome for Mac")
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    app = Source(title="Hours × cost", html='<input type="number"><button>Calculate</button><output></output><a download="result.csv">Export</a>',
        css="", javascript="""document.querySelector('button').onclick = () => {
          document.querySelector('output').textContent = Number(document.querySelector('input').value)*25;
        }
        document.querySelector('a').href = URL.createObjectURL(new Blob(['total\\n100'], {type:'text/csv'}));""")
    path = tmp_path / "index.html"
    path.write_text(_document(app))
    with sync_playwright() as pw:
        # A temporary profile opens the first blank page within Chrome's launch timeout.
        context = pw.chromium.launch_persistent_context(
            "", channel="chrome", chromium_sandbox=True, offline=True, timeout=15000)
        page = context.pages[0]
        page.goto(path.as_uri())
        frame = page.frame_locator("iframe")
        frame.locator("input").fill("4")
        button = frame.get_by_role("button")
        # Before the app has painted, Chrome can send the click to the outer iframe.
        button.evaluate("""() => new Promise((done, fail) => {
            new PerformanceObserver(() => done()).observe({type: 'paint', buffered: true});
            setTimeout(() => fail(Error('App did not paint')), 3000);
        })""")
        button.click(timeout=3000)
        assert frame.locator("output").text_content() == "100"
        with page.expect_download(timeout=3000) as event:
            frame.get_by_text("Export").click()
        assert event.value.suggested_filename == "result.csv"
        assert event.value.path().read_text() == "total\n100"
        context.close()


def test_unconfigured_model_in_chat_shows_setup_without_starting_build(venture, monkeypatch):
    from app.credits import metered
    from app.credits.errors import CreditsUnavailable
    from desktop_runtime import agent_status

    client, vid, _ = venture
    monkeypatch.setattr(agent_status, "statuses", lambda **kwargs: [])

    async def missing(*args, **kwargs):
        raise CreditsUnavailable()

    monkeypatch.setattr(metered, "llm", missing)
    reply = client.post(f"/ventures/{vid}/chat", json={"message": "Build an app to check invoices for duplicate charges."})
    assert reply.status_code == 200 and "Keys and connections" in reply.text
    assert client.get(f"/ventures/{vid}/model-apps").json() == []


def test_confirmed_service_offers_an_example_in_chat_without_a_coding_tool(venture, monkeypatch):
    from app.builder import ctl
    from app.chat import build_moves, next_moves
    from app.db.models import ChatMessage, Venture
    from app.state import db
    from app.ventures.current_idea import current_revision
    from core.clock import utcnow

    from tests.company_os_harness import append_idea_revision
    from tests.unit.test_autonomous_experiments import confirm_saved_idea

    client, vid, _ = venture
    confirm_saved_idea(vid)
    request = "An invoice audit service for warehouses. Start with a private example. Do not build an app."
    fields = {"project_intent": "startup", "offer": request, "customer": "warehouses",
              "desired_outcome": "Can the monthly fee pay for itself?", "_questions_skipped": True}
    with db()() as session:
        owner = session.get(Venture, vid)
        owner.raw_idea = request
        append_idea_revision(session, current_revision(owner, session).id, structured=json.dumps(fields))
        session.commit()
    monkeypatch.setattr(ctl, "local_tool", lambda *_, **kw: "codex")
    for asked in (False, True):
        offer = next_moves.compose(vid, requested=asked)
        [action] = offer["actions"]
        assert action["action"] == "chat.reply"
        assert "synthetic" in action["payload"]["text"].lower()
        assert "in chat" in action["payload"]["text"].lower()
        assert "coding tool" not in offer["body_md"] and "warehouses" in offer["body_md"]
    assert client.get(f"/ventures/{vid}/model-apps").json() == []
    with db()() as session:
        session.add(ChatMessage(id="asked", workspace_id=session.get(Venture, vid).workspace_id, venture_id=vid,
            role="user", body_md="Write a synthetic audit worksheet with one bad invoice.", created_at=utcnow()))
        session.commit()
    assert build_moves.recommendation(vid, {"idea": {"confirmed": True}}) is None


def test_local_confirmed_private_workflow_survives_a_missing_test_proposal(venture):
    """A private prototype for a business is not a defect in an existing app."""
    from app.chat import build_moves
    from app.db.models import ChatMessage, Venture
    from app.state import db
    from app.ventures.current_idea import current_revision

    from tests.company_os_harness import append_idea_revision
    from tests.unit.test_autonomous_experiments import confirm_saved_idea

    client, vid, wid = venture
    confirm_saved_idea(vid)
    workflow = "Group duplicate bug reports by error code and show the affected tickets."
    request = "A SaaS for support teams. Start with a private browser app on my computer. " + workflow
    fields = {"project_intent": "personal", "offer": "A private browser app for support teams",
              "workflow": workflow, "_questions_skipped": True}
    with db()() as session:
        owner = session.get(Venture, vid)
        owner.raw_idea = request
        session.add(ChatMessage(id="brief", workspace_id=wid, venture_id=vid, role="user",
                                body_md=request, created_at=owner.created_at))
        revision = append_idea_revision(session, current_revision(owner, session).id, structured=json.dumps(fields)).id
        session.commit()
    assert build_moves.recommendation(vid, {"idea": {"confirmed": False}}) is None
    offer = client.post(f"/ventures/{vid}/chat/confirm", json={"action": "whats_next", "payload": {}}).json()
    assert workflow in offer["body_md"] and "coding tool" not in offer["body_md"]
    assert offer["actions"][0]["payload"] == {"first_test_revision": revision}
    with db()() as session:
        revision = append_idea_revision(session, revision, structured=json.dumps({
            **fields, "project_intent": "startup", "customer": "support teams", "workflow": "", "offer": request})).id
        session.commit()
    assert build_moves.first_example(vid).revision == revision
    longer = request + " Keep the original CSV and display how many tickets were unclassified." * 6
    with db()() as session:
        revision = append_idea_revision(session, revision, structured=json.dumps({
            **fields, "project_intent": "startup", "workflow": longer})).id
        session.commit()
    assert longer in build_moves.first_example(vid).test
    next_move = client.post(f"/ventures/{vid}/chat/confirm", json={"action": "whats_next", "payload": {}}).json()
    assert len(next_move["body_md"]) < 360 and "may charge" in next_move["body_md"]
    assert next_move["actions"][0]["payload"] == {"first_test_revision": revision}
    # Recover a saved proposal where the original app request lost its method.
    proposed = "Proposed private test: Group four mock bug reports. Stop if a duplicate is counted twice."
    with db()() as session:
        revision = append_idea_revision(session, revision, structured=json.dumps({
            **fields, "project_intent": "startup", "customer": "support teams",
            "offer": "A private browser app to group bug reports", "_selected_test": proposed})).id
        session.commit()
    assert build_moves.first_example(vid).test == proposed
    for change in ({"_pivot": True}, {"_selected_test": "Review a website"}, {"offer": "A consulting service"}):
        with db()() as session:
            revision = append_idea_revision(session, revision, structured=json.dumps(fields | change)).id
            session.commit()
        assert build_moves.first_example(vid) is None


def test_local_original_request_must_match_the_confirmed_product_and_workflow(venture):
    from app.chat.build_moves import first_example
    from app.db.models import Venture
    from app.state import db
    from app.ventures.current_idea import current_revision

    from tests.company_os_harness import append_idea_revision
    from tests.unit.test_autonomous_experiments import confirm_saved_idea

    _, vid, _ = venture
    confirm_saved_idea(vid)
    offer = "BillMatch flags disputed invoices for accounting firms."
    workflow = "Compare invoice totals against purchase orders."
    brief = f"{offer} Build a private browser app. {workflow} Save the last report."
    fields = {"offer": offer, "workflow": workflow, "customer": "accounting firms",
              "project_intent": "startup", "_questions_skipped": True}

    def saved(source=brief, **changes):
        with db()() as session:
            owner = session.get(Venture, vid)
            owner.raw_idea = source
            append_idea_revision(session, current_revision(owner, session).id, structured=json.dumps(fields | changes))
            session.commit()
        return first_example(vid)

    assert saved().brief == brief
    summary = {"workflow": "Match invoice totals with the purchase orders.", "desired_outcome": "Save the last report."}
    assert saved(**summary).brief == brief
    assert saved(**summary, _answered_fields={"workflow": summary["workflow"]}) is None
    assert saved(workflow="Calculate mileage.", desired_outcome="Save the last report.") is None
    for edit in ({"customer": "Landlords"}, {"desired_outcome": "Publish a comparison page."}):
        assert saved(**edit, _answered_fields=edit) is None
    assert saved(offer="A bookkeeping service for accounting firms.") is None
    assert saved(workflow="Show a chart of overdue supplier documents.") is None
    assert saved(workflow="") is None
    assert saved(_pivot=True) is None
    assert saved(_test_requested=True) is None
    assert saved(_website_answers={"offer": offer}) is None
    assert saved(offer=brief, _website_answers={"offer": brief}) is None
    assert saved(_corrects_revision_id="previous") is None
    assert saved(constraints=["Do not build anything."]) is None
    for change in ("Don't build yet.", "Use my Codex.", "Use my project folder.", "Research only."):
        assert saved(brief + " " + change) is None
    for change in ("No private app.", "Build a website.", "I use a private app.", '"Build a private app."', ""):
        assert saved(f"{offer} {change} {workflow}") is None


def test_local_approved_first_example_survives_skip_and_never_builds_twice(venture, monkeypatch):
    from app.credits import metered
    from app.db.models import Venture
    from app.state import db
    from app.ventures.current_idea import current_revision, revision_fields

    from tests.company_os_harness import append_idea_revision
    from tests.unit.test_autonomous_experiments import confirm_saved_idea

    client, vid, _ = venture
    confirm_saved_idea(vid)
    base = f"/ventures/{vid}"
    calls = []
    check = "Proposed private test: Check four valid delivery records and two repeats. Stop if a repeat is missed."
    original = "Build a private app. Paste delivery,carrier,ref and match only carrier plus ref, even across dates."

    async def model(messages, **opts):
        assert opts["purpose"] == "build.model"
        calls.append((json.loads(messages[-1]["content"]), opts["request_id"]))
        data = {"title": "Freight", "html": "<p>Check deliveries</p>", "css": "", "javascript": "void 0;"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(data)))])

    monkeypatch.setattr(metered, "llm", model)

    def advance():
        with db()() as session:
            owner = session.get(Venture, vid)
            owner.raw_idea = original
            current = current_revision(owner, session)
            fields = {**revision_fields(current), "_questions_skipped": True, "_selected_test": check,
                      "_first_test_method": "private_app"}
            new = append_idea_revision(session, current.id, structured=json.dumps(fields))
            revision = new.id
            session.commit()
            return revision

    def click(action, **payload):
        response = client.post(base + "/chat/confirm", json={"action": action, "payload": payload})
        assert response.status_code == 200, response.text[:240]
        return response.json()

    stale = advance()
    revision = advance()
    offer = click("whats_next")
    step = offer["actions"][0]
    assert step["label"] == "Build and test with my model", offer
    assert check in offer["body_md"]
    assert step["payload"] == {"first_test_revision": revision}
    assert not calls
    click(step["action"], first_test_revision=stale)
    assert not calls
    reply = click(step["action"], **step["payload"])
    assert "built a private" in reply["body_md"], reply
    click(step["action"], **step["payload"])
    assert len(calls) == 1 and check in calls[0][0]["request"] and revision in calls[0][1]
    assert original in calls[0][0]["request"]
    assert len(client.get(base + "/model-apps").json()) == 1
    stored = client.get(base + "/chat").json()["items"]
    assert not any((action.get("payload") or {}).get("first_test_revision") for row in stored for action in row["actions"])
    assert "Build and test with my model" not in str(click("whats_next")["actions"])
