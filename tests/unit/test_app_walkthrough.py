"""Check the user's saved product, including independent readback and chat Stop."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.company_os_harness import load_company_os_app
from tests.unit.product.test_computer_use_jobs import _client


def quote():
    from app.api.model_apps import Source

    return Source(title="Consulting quote", css="", html="""
      <label>Hours <input type="number" id="hours"></label>
      <label>Service <select id="work"><option>Review</option><option>Setup</option></select></label>
      <button>Calculate</button><output></output>""", javascript="""
      document.querySelector('button').onclick = () => {
        const price = document.querySelector('#work').value === 'Setup' ? 25 : 10;
        document.querySelector('output').value = '$' + price * Number(document.querySelector('#hours').value)
      };""")


def move(action, index, value=""):
    return dict(action=action, index=index, value=value)


def response(steps, expected="$100"):
    data = json.dumps(dict(steps=steps, expected=expected))
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=data))])


def test_only_an_empty_background_browser_can_restart_before_the_first_action():
    load_company_os_app()
    pytest.importorskip("playwright.async_api")
    from app.api.app_walkthrough import _blank_page
    from app.chat.local_desktop import Blocked

    class Chrome:
        def __init__(self):
            self.calls = []

        async def launch(self, **opts):
            self.calls.append("start")
            assert opts["chromium_sandbox"]
            return self

        async def new_context(self, **opts):
            assert opts["offline"] and not opts["accept_downloads"]
            return self

        async def new_page(self):
            if self.calls.count("start") == 1:
                raise TimeoutError
            return self

        def set_default_timeout(self, _timeout):
            pass

        async def close(self):
            self.calls.append("close")

    async def exercise():
        chrome = Chrome()
        with pytest.raises(TimeoutError):
            async with _blank_page(chrome, visible=False):
                chrome.calls.append("act")
                raise TimeoutError
        assert chrome.calls == ["start", "close", "start", "act", "close"]
        chrome.calls.clear()
        with pytest.raises(Blocked):
            async with _blank_page(chrome, visible=True):
                pytest.fail("A visible window must stay closed")
        assert chrome.calls == ["start", "close"]

    asyncio.run(exercise())


def test_private_chat_walks_latest_saved_app_once_and_checks_textedit(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app.api import desktop_documents, app_walkthrough
    from app.ventures import desktop

    venture = client.post("/ventures", json={"raw_idea": "Estimate onboarding fees", "start": False}).json()
    vid, wid = venture["id"], venture["workspace_id"]
    chat = f"/ventures/{vid}/chat"
    private = client.post(chat + "/conversations", json={"idempotency_key": "walkthrough-1"}).json()
    calls, opened = [], []

    async def walk(source, goal, **options):
        calls.append((source, goal, options))
        return app_walkthrough.Walkthrough(verified=True, expected="$100", steps=["Clicked Calculate"],
                                          message="Verified a new result: $100.")

    def read_back(app, path):
        assert app == "TextEdit" and path.suffix == ".txt" and path.stat().st_mode & 0o077 == 0
        opened.append(path.read_text())
        return True

    monkeypatch.setattr(app_walkthrough, "walkthrough", walk)
    monkeypatch.setattr(desktop_documents, "open_document", read_back)
    monkeypatch.setattr(desktop_documents, "_mac", lambda: True)
    message = "Test my latest app in Chrome: enter four hours of Setup. Expect: $100. Open the report in TextEdit."
    def send(nonce, text=message):
        result = client.post(chat, json={"idempotency_key": nonce, "message": text, "conversation_id": private["id"]})
        assert result.status_code == 200, result.text
        return result.json()["body_md"]

    assert "build" in send("no-product").lower()
    assert not calls and not opened
    source = quote()
    old = source.model_copy(update={"title": "Outdated version"})
    from tests.company_os_harness import founder_chat
    with founder_chat({**client.get(chat + "/conversations").json(), "default_conversation_id": private["id"]}):
        prior = desktop.save_browser_app(vid, old.title, old.model_dump_json())
        current = desktop.save_browser_app(vid, source.title, source.model_dump_json(), previous=prior["id"])
    for _ in range(2):
        body = send("walk-once")
        assert "Verified" in body and "$100" in body and "TextEdit" in body
    assert len(calls) == len(opened) == 1
    history = client.get(chat, params={"conversation_id": private["id"]}).json()["items"]
    assert history[-1]["kind"] == "desktop_result"
    app, goal, options = calls[0]
    assert app == source and "four hours" in goal and "TextEdit" not in goal
    assert options["visible"] and options["expected"] == "$100"
    assert (options["workspace_id"], options["venture_id"]) == (wid, vid)
    assert all(s in opened[0] for s in ("Consulting quote", "Clicked Calculate", "$100"))
    send("no-browser", "Test my latest app in Chrome. Don't open Chrome or make any files.")
    send("no-site", "Test my latest app in Chrome: sign in at https://example.org.")
    client.post(chat + "/stop", json={"conversation_id": private["id"], "nonce": "stopped"})
    assert "stop" in send("stopped").lower()
    assert len(calls) == len(opened) == 1

    from app.api import model_apps
    from fastapi import HTTPException

    previews = []

    def preview(venture, key):
        previews.append((venture, key))
        if len(previews) > 1:
            raise HTTPException(503, "Couldn’t open a private preview.")
        return {"id": key, "requested": True}

    monkeypatch.setattr(model_apps, "open_preview", preview)
    for _ in range(2):
        body = send("open-once", "Open my latest app")
        assert "asked" in body and "browser" in body and source.title in body
    assert previews == [(vid, current["id"])]
    assert "Couldn’t" in send("open-twice", "Open my app in my browser")
    assert len(previews) == 2
    for i, suffix in enumerate((" without publishing it", ". Do not publish.", " without sharing it")):
        assert "Verified" in send(f"private-{i}", "Test my app" + suffix)
        assert calls[-1][1] == "Check the main workflow with one realistic example."
    assert len(calls) == 4
    for i, suffix in enumerate((" without opening Chrome", ". Don't test it", " without publishing or opening it")):
        assert "left your apps closed" in send(f"stop-{i}", "Test my app" + suffix)
    assert len(calls) == 4


@pytest.fixture
def runner(monkeypatch):
    load_company_os_app()
    from app.api import app_walkthrough
    from desktop_runtime.cu_browser.chrome import CHROME_BIN
    if not Path(CHROME_BIN).is_file():
        pytest.skip("Requires installed Chrome")
    pytest.importorskip("playwright.async_api")
    plans, prompts = [], []

    async def decide(messages, **kwargs):
        assert kwargs["workspace_id"] == "w" and kwargs["venture_id"] == "v" and kwargs["purpose"] == "build.model"
        prompts.append(json.loads(messages[-1]["content"]))
        return plans.pop(0)

    monkeypatch.setattr(app_walkthrough.metered, "llm", decide)

    def run(source, goal="Calculate a four-hour setup quote", **extra):
        return asyncio.run(app_walkthrough.walkthrough(source, goal,
                                                       workspace_id="w", venture_id="v", **extra))
    return plans, prompts, run


def test_live_browser_multistep_check_and_false_completion(runner):
    plans, prompts, run = runner
    source = quote()
    steps = [move("fill", 0, "4"), move("choose", 1, "Setup"), move("click", 2)]
    plans.extend([response(steps), response(steps)])
    checked = run(source, expected="$100")
    assert checked.verified and len(checked.steps) == 3 and "$100" in checked.message
    assert "Hours" in str(prompts[0]) and "Setup" in str(prompts[0])
    assert "querySelector" not in str(prompts[0])
    # Identical model plan, incorrect implementation. No positive receipt from a click alone.
    broken = source.model_copy(update={"javascript": source.javascript.replace("25 :", "250 :")})
    failed = run(broken, expected="$100")
    assert not failed.verified and failed.expected == "$100"
    assert "“$1000”" in failed.message
    assert len(prompts) == 2


def test_empty_followup_plan_keeps_observed_amounts_and_original_expectation(runner):
    from app.api.model_apps import Source

    plans, prompts, run = runner
    app = Source(title="Batch estimate", css="", html="""
        <label>Jobs<textarea></textarea></label><button>Analyze batch</button>""", javascript="""
        document.querySelector('button').onclick = () => {
          const [name, jobs, minutes, rate] = document.querySelector('textarea').value.split(',');
          const total = jobs * minutes * rate;
          document.body.innerHTML = '<p>1 job</p><p>Batch ranked</p><p>Review</p><p>Costs</p>' +
            '<output id="total">$' + total.toFixed(2) + '</output>' +
            '<output id="saving">$' + (total / 2).toFixed(2) + '</output>' +
            '<table><tr><td>' + name + '</td><td>$' + total.toFixed(2) + '</td></tr></table>' +
            '<button>View job</button>';
        };""")
    line = "unit-tests,10,5,0.40"
    plans.extend([response([move("fill", 0, line), move("click", 1)], "$700.00"), response([], "$20.00")])
    result = run(app, goal=f"Paste the line {line} and click Analyze batch.", expected="$700.00")
    assert not result.verified and result.expected == "$700.00" and "$700.00" in result.message, result
    assert result.message.count("$20.00") == 1 and "$10.00" in result.message
    assert len(result.steps) == 2 and len(prompts) == 2 and prompts[1]["expected"] == "$700.00"


@pytest.mark.parametrize("after", ["", "<button disabled>Done</button>"])
def test_finished_screen_reports_new_output_without_another_plan(runner, after):
    from app.api.model_apps import Source

    plans, prompts, run = runner
    app = Source(title="Ticket queue", css="", html="<button>Resolve</button>", javascript=f"""
        document.querySelector('button').onclick = () => {{
          document.body.innerHTML = '<p>A</p><p>B</p><p>C</p><output>Needs triage</output>{after}';
        }};""")
    plans.append(response([move("click", 0)], "Resolved"))
    result = run(app, goal="Resolve the first ticket")
    assert not result.verified and "Resolved" in result.message and "Needs triage" in result.message, result
    assert len(prompts) == 1


def test_late_private_fields_and_errors_suppress_even_correct_outputs(runner):
    from app.api.model_apps import Source

    plans, prompts, run = runner
    for update in ("document.body.insertAdjacentHTML('beforeend', '<input>'.repeat(60) + '<input type=password>');",
                   "document.body.insertAdjacentHTML('beforeend', '<p role=alert>Failed check</p>');",
                   "throw new Error('Do not repeat this');"):
        app = Source(title="Status check", css="", html="<button>Check</button>", javascript=f"""
            document.querySelector('button').onclick = () => {{
              document.body.innerHTML = '<output>Success</output><p>Private notes</p>';
              {update}
            }};""")
        plans.append(response([move("click", 0)], "Success"))
        result = run(app, goal="Check the status")
        assert not result.verified and "Success" not in result.message and "Private notes" not in result.message, result
    assert len(prompts) == 3


def test_saved_example_follows_enabled_controls_but_not_replaced_targets(runner):
    from app.api.model_apps import Plan, Source

    _, prompts, run = runner
    plan = Plan.model_validate({"steps": [move("fill", 0, "4"), move("click", 2)], "expected": "4 hours"})
    source = Source(title="Time log", html="""
        <input id="hours"><button id="reset" disabled>Clear</button>
        <button id="total" disabled>Calculate</button><output></output>""", css="", javascript="""
        const total = document.querySelector('#total');
        document.querySelector('#hours').oninput = () => {
            document.querySelector('#reset').disabled = false;
            total.disabled = false;
        };
        total.onclick = () => document.querySelector('output').value = document.querySelector('#hours').value + ' hours';
        """)
    checked = run(source, script=plan)
    assert checked.verified and checked.steps[-1] == "Clicked Calculate"
    # A validation error can disappear or appear elsewhere when the value changes.
    dynamic = source.model_copy(update={"html": source.html + "<button id='issue'>Fix row 2</button>",
        "javascript": source.javascript.replace("total.disabled = false;",
            "total.disabled = false;document.getElementById('issue').remove();")})
    assert run(dynamic, script=plan).verified
    for changed in ("total.textContent = 'Remove';", "total.disabled = true;",
                    "total.insertAdjacentHTML('afterend', '<input type=password>');",
                    "total.insertAdjacentHTML('beforebegin', '<button>Another action</button>');",
                    "document.querySelector('input').type = 'password';"):
        other = source.model_copy(update={"javascript": source.javascript.replace(
            "total.disabled = false;", "total.disabled = false;" + changed)})
        result = run(other, script=plan)
        assert not result.verified and len(result.steps) == 1, result
    assert not prompts


def test_saved_example_clicks_a_partially_visible_action_in_the_frame(runner):
    from app.api.model_apps import Plan, Source

    _, prompts, run = runner
    plan = Plan.model_validate({"steps": [move("fill", 0, "4"), move("click", 1)], "expected": "4 items"})
    page = Source(title="Count items", html="<textarea></textarea><button>Count</button><output></output>",
        css="body{min-height:150vh}button{position:absolute;left:30px;top:calc(100vh - 12px);height:50px}",
        javascript="""document.querySelector('button').onclick = () => {
          document.querySelector('output').value = document.querySelector('textarea').value + ' items'
        };""")
    result = run(page, script=plan)
    assert result.verified and result.steps[-1] == "Clicked Count" and not prompts


def test_saved_example_activates_a_low_but_fully_visible_button_once(runner):
    from app.api.model_apps import Plan, Source

    _, prompts, run = runner
    plan = Plan.model_validate({"steps": [move("click", 0)], "expected": "Report 1"})
    page = Source(title="Ledger", html="<button>Generate</button><output></output>",
        css="button{position:absolute;left:100px;bottom:38px;height:43px}", javascript="""
        let calls = 0;
        document.querySelector('button').onclick = () => {
            document.querySelector('output').value = 'Report ' + (++calls);
        };""")
    result = run(page, script=plan)
    assert result.verified and len(result.steps) == 1 and "Generate" in result.steps[0] and not prompts, result


@pytest.mark.parametrize("mutation", [
    "",
    "first.before(second);",
    "second.textContent = 'Other';",
    "second.remove();",
    "restore.before(document.createElement('button'));",
    "restore.replaceWith(restore.cloneNode(true));",
    "restore.textContent = 'Different action';",
    "restore.hidden = true;",
])
def test_saved_example_can_reveal_only_the_same_trailing_button(runner, mutation):
    from app.api.model_apps import Plan, Source

    _, prompts, run = runner
    plan = Plan.model_validate({"steps": [move("click", 0), move("click", 2)], "expected": "90.28%"})
    source = Source(title="Uptime", css="", html="""
      <button id="first">Edit report</button><button id="second">Help</button>
      <button id="restore" hidden>Restore</button><output></output>""", javascript=f"""
      const [first, second, restore] = document.querySelectorAll('button');
      const value = document.querySelector('output');
      value.value = window.project.state?.uptime || 'Draft';
      first.onclick = () => {{
          restore.hidden = false;
          {mutation}
      }};
      document.addEventListener('click', e => {{
          if (e.target !== first) {{
              value.value = '90.28%';
              window.project.save({{uptime: value.value}});
          }}
      }});""")
    result = run(source, script=plan)
    assert not prompts
    if mutation:
        assert not result.verified and len(result.steps) == 1, result
    else:
        assert result.verified and result.restored and len(result.steps) == 2, result


def test_plan_is_bound_to_first_observed_state_and_precommitted_result(runner):
    from app.api.model_apps import Source
    plans, prompts, run = runner
    dynamic = Source(title="Customer reviews", html="<button>Review</button>", css="", javascript="""
      document.querySelector('button').onclick = () => {
          document.body.innerHTML = '<button>Resolve</button><output>Needs triage</output>';
          document.querySelector('button').onclick = () => document.querySelector('output').value='Resolved';
      }""")
    plans.extend([response([move("click", 0)], "Resolved"), response([move("click", 0)], "Wrong result")])
    checked = run(dynamic)
    assert checked.verified and checked.expected == "Resolved"
    assert "Review" in str(prompts[0]) and "Resolve" in str(prompts[1])
    assert len(prompts) == len(checked.steps) == 2


def test_existing_label_and_private_form_never_count_as_verified(runner):
    plans, prompts, run = runner
    source = quote()
    plans.append(response([move("click", 2)], "$100"))
    assert not run(source.model_copy(update={"html": source.html + "<p>$100</p>"})).verified
    assert not run(source.model_copy(update={"html": '<input type="password">' + source.html})).verified
    assert not run(source, expected="password: synthetic-private-field").expected
    assert len(prompts) == 1
    plans.append(response([], "Done"))
    empty = run(source)
    assert not empty.verified and not empty.steps and "couldn’t plan a safe test" in empty.message


def test_open_private_reply_in_numbers_via_chat_is_scoped_and_repeat_safe(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app.api import desktop_documents
    from app.chat import assistant
    from app.chat.store import append_message

    venture = client.post("/ventures", json={"raw_idea": "Convert SaaS trials", "start": False}).json()
    vid = venture["id"]
    chat = f"/ventures/{vid}/chat"
    private, other = [
        client.post(chat + "/conversations", json={"idempotency_key": key}).json()["id"]
        for key in ("plan-prices", "elsewhere")
    ]
    saved, calls = [], []

    def read(app, path):
        saved.append((app, path.read_text()))
        return True

    async def plan(messages, **kwargs):
        assert kwargs["purpose"] == "desktop.document"
        calls.append(json.loads(messages[-1]["content"]))
        result = json.dumps(dict(app="Numbers", content="Plan,Trials\nStarter,13"))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=result))])

    monkeypatch.setattr(desktop_documents, "_mac", lambda: True)
    monkeypatch.setattr(desktop_documents, "open_document", read)
    monkeypatch.setattr(desktop_documents.metered, "llm", plan)

    def send(key, text="Turn that into a tracker in Numbers."):
        result = client.post(chat, json={"idempotency_key": key, "message": text, "conversation_id": private})
        assert result.status_code == 200, result.text
        return result.json()["body_md"]

    from app.tenancy import bind
    actor = client.get("/auth/session").json()["subject"]

    def answer(key, body):
        with bind(workspace_id=venture["workspace_id"], venture_id=vid, actor=actor):
            append_message(vid, role="assistant", body_md=body, conversation_id=key)

    assert "reply" in send("empty").lower()
    answer(private, "Starter has 13 trials.")
    answer(other, "Unrelated project.")
    for _ in range(2):
        assert "Opened and checked" in send("new-sheet")
    assert saved == [("Numbers", "Plan,Trials\nStarter,13\n")]
    assert len(calls) == 1 and calls[0]["answer"] == "Starter has 13 trials."
    answer(private, "Please use the previous plan.")
    assert "different app" in send("wrong-app", "Put your last answer in Pages.")
    assert len(saved) == 1
    csv = 'item,amount\n"parts, new",346\n"last, return",-16\n'
    answer(private, "Audit\n```csv\n" + csv + "```")
    answer(other, "Unrelated\n```csv\nNever,Copy\nA,99\n```")

    async def explain(*args, **kwargs):
        return "I can explain how to save the worksheet."

    monkeypatch.setattr(assistant, "_complete", explain)
    before = set((tmp_path / "Desktop drafts").iterdir())
    for index, text in enumerate(("Don't send the worksheet to Numbers.", "Save this table to Numbers but don't send it.",
                                  "Export to Numbers.", "Save this exact worksheet.", "Save this table to Numbers or Pages.",
                                  "How do I export the latest CSV to Numbers?", "Can you explain how to save this worksheet in Numbers?")):
        assert "Opened and checked" not in send(f"hold-{index}", text)
    assert len(saved) == 1 and set((tmp_path / "Desktop drafts").iterdir()) == before

    requests = ("Open the latest worksheet in Numbers.", "Please export the latest CSV to Numbers.",
                "Save this exact worksheet in Apple Numbers.")
    for index, text in enumerate(requests):
        for _ in range(2):
            assert "Opened and checked" in send(f"sheet-{index}", text)
    assert saved[1:] == [("Numbers", csv)] * len(requests)
    assert len(calls) == 2  # Only the earlier tracker and rejected Pages conversion needed a model.
    answer(private, "Table\n| Item | Amount |\n|---|---|\n| A | 346 |")
    assert "CSV" in send("no-csv", "Save this exact worksheet to Numbers.")
    answer(private, "Unclear\n```csv\nA,B\n1,2\n```\n```csv\nC,D\n3,4\n```")
    assert "one" in send("ambiguous", "Open the latest CSV in Numbers.").lower()
    answer(private, "Invalid\n```csv\nA,B\n1,=4\n```")
    assert "plain values" in send("invalid", "Put this table in Apple Numbers.")
    assert len(calls) == 2 and len(saved) == 1 + len(requests)


def test_new_storage_is_isolated_and_a_delayed_result_is_checked(runner):
    from app.api.model_apps import Source

    plans, _, run = runner
    source = Source(title="Private issue log", html="<button>Record</button><output></output>", css="", javascript="""
        const count = window.project.state?.count || 0;
        document.querySelector('button').onclick = () => {
          window.project.save({count: count + 1});
          setTimeout(() => document.querySelector('output').value = 'Issue ' + (count + 1), 425);
        };""")
    plans.extend([response([move("click", 0)], "Issue 1") for _ in range(2)])
    for _ in range(2):
        result = run(source)
        assert result.verified and result.steps == ["Clicked Record"]
        assert result.restored is False and "reopen" in result.message


def test_only_a_visible_result_after_reopening_proves_recovery(runner):
    from app.api.model_apps import Plan

    _, prompts, run = runner
    plan = Plan.model_validate({"steps": [move("fill", 0, "4"), move("choose", 1, "Setup"), move("click", 2)],
                                "expected": "$100"})
    base = quote()
    persistent = base.model_copy(update={"javascript": base.javascript + """
      const output = document.querySelector('output');
      output.value = window.project.state?.total || '';
      document.querySelector('button').addEventListener('click',()=>window.project.save({total:output.value}));
    """})
    for source, restored in ((base, False), (persistent, True)):
        result = run(source, script=plan)
        assert result.verified and result.restored is restored and "reopen" in result.message.lower(), result
    assert not prompts


def _check_net(runner, *, initial="", changed="", restored=""):
    from app.api.model_apps import Plan, Source

    _, prompts, run = runner
    plan = Plan.model_validate({"steps": [move("click", 0)], "expected": "+$600"})
    source = Source(title="Revenue", css="", html="""
        <button>Calculate</button><output id="net">+$1,000</output>
        <table><tr><td>One account</td><td>+$600</td></tr></table>""", javascript=f"""
        const net = document.getElementById('net');
        {initial}
        if (window.project.state) {{
            net.value = window.project.state.total;
            {restored}
        }}
        document.querySelector('button').onclick = () => setTimeout(() => {{
            net.value = '+$600';
            {changed}
            window.project.save({{total: net.value}});
        }}, 250);
    """)
    result = run(source, goal="Calculate net revenue", script=plan)
    assert not prompts
    return result


def test_existing_table_amount_can_be_a_new_persistent_net_result(runner):
    result = _check_net(runner)
    assert result.verified and result.restored and result.steps == ["Clicked Calculate"], result


@pytest.mark.parametrize("changes", [
    {"initial": "net.value = '+$600';"},
    {"initial": "net.removeAttribute('id');"},
    {"initial": "net.hidden = true;", "changed": "net.hidden = false;"},
    {"initial": "net.insertAdjacentHTML('afterend', '<span hidden id=net></span>');"},
    {"changed": "net.hidden = true;"},
    {"changed": "net.id = 'other';"},
    {"changed": "net.value = '+$6000';"},
    {"changed": "net.insertAdjacentHTML('afterend', '<output id=net>+$600</output>');"},
    {"changed": "net.insertAdjacentHTML('afterend', '<output id=gross>+$600</output>');"},
    {"changed": "return;"},
    {"restored": "net.value = '+$1,000';"},
    {"restored": "net.hidden = true;"},
    {"restored": "net.id = 'other';"},
    {"restored": "net.insertAdjacentHTML('afterend', '<span hidden id=net></span>');"},
])
def test_existing_amount_needs_the_same_unique_visible_output_after_reopening(runner, changes):
    result = _check_net(runner, **changes)
    assert not result.verified and not result.restored, result


def test_example_activates_a_new_button_low_in_the_scrolled_frame(runner):
    from app.api.model_apps import Plan, Source

    _, prompts, run = runner
    app = Source(title="Quotes", html="<button>Load sample</button><output></output>", css="", javascript="""
        function load() {
          const b = document.createElement('button');
          b.style = 'display:block;margin-top:124vh;margin-bottom:50px;height:22px';
          b.textContent='Return to saved batch';
          b.onclick=()=>document.querySelector('output').value='Restored 2 quotes';
          document.body.append(b);
        }
        load();
    """)
    plan = Plan.model_validate({"steps": [move("click", 1)], "expected": "Restored 2 quotes"})
    result = run(app, script=plan)
    assert result.verified and len(result.steps) == 1 and not prompts, result


def test_stopping_while_the_model_works_prevents_the_first_action(runner, monkeypatch):
    from app.api import app_walkthrough

    plans, prompts, run = runner
    plans.append(response([move("click", 2)], "$0"))

    def cancel_after_request():
        if prompts:
            raise app_walkthrough.Blocked("Stopped.")

    monkeypatch.setattr(app_walkthrough, "check_active", cancel_after_request)
    stopped = run(quote())
    assert not stopped.verified and stopped.steps == [] and "Stopped" in stopped.message
