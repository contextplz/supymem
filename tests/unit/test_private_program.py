import io
import json
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from tests.unit.chat.test_build_routing import venture as venture

mac = pytest.mark.skipif(sys.platform != "darwin", reason="Uses the Mac desktop isolation profile")


@mac
def test_own_model_runs_in_a_fresh_local_folder_and_stops_on_limits():
    from tests.company_os_harness import load_company_os_app

    load_company_os_app()
    from desktop_runtime.private_program import ProgramError, run

    add = "return String(input.split(',').reduce((sum, value) => sum + Number(value), 0))"
    assert run(add, ["150,-12", "17,0", "0,0"]) == ["138", "17", "0"]
    with pytest.raises(ProgramError, match="limit"):
        run("while(true) {}", ["sample"], seconds=1)
    with pytest.raises(ProgramError):
        run("return input.repeat(50000)", ["this will not fit"])
    with pytest.raises(ProgramError):
        run("return (", ["a"])
    polling = 0

    def cancel():
        nonlocal polling
        polling += 1
        if polling == 3:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        run("while(true) {}", ["3"], active=cancel)
    assert run("return input.toUpperCase()", ["still useful"]) == ["STILL USEFUL"]


SAMPLES = [{"input": "100,20", "expected": "80"}, {"input": "50,50", "expected": "0"}]
QUESTION = (
    "Our paid accounts generate $29 each and cost $4 per month to serve. Fixed costs are $2201 monthly. "
    "How many accounts cover all costs? Round up."
)
PROMPT = (
    "Write and run a local script to subtract refunds from revenue in cents. Use a single CSV row. "
    "Return the number only.\nInput:\n3451,823\nExpected: 2628"
)
GOOD = "const [a,b] = input.split(',').map(Number); return String(a-b)"


def test_local_script_has_a_clear_scope_and_separates_rows_from_instructions():
    from tests.company_os_harness import load_company_os_app

    load_company_os_app()
    from app.ventures.private_script import Request, request

    assert request(PROMPT) == Request(PROMPT.splitlines()[0], "3451,823", "2628")
    for lead in ["Compute", "Please calculate", "Use local code to get", "Can you write and test a script for"]:
        task = lead + " the total of these two rows."
        assert request(task + "\nInput:\n20\n40\nExpected result: 60") == Request(task, "20\n40", "60")
    assert request("Run my script again.\nInput:\n99,12") == Request("", "99,12", None)
    for text in (
        "Can you explain how to write a script?",
        "Write and run a script with Codex",
        "Write and run a script tomorrow",
        "Write and run a script but don't start yet",
        "Use code to send an email",
        "Use code to deploy a change",
        "Calculate the cost with Cursor",
        "Create and test a script in my repo",
        "Use code to read my project folder",
        "Run my script every day",
        "Write and run a Python script",
        "Use local code to install a library",
    ):
        assert request(text + "\nInput:\n20") is None, text
    assert request("Calculate the likely market size") is None


def install(monkeypatch, code):
    from app.credits import metered

    calls = []

    async def model(messages, **options):
        assert options["purpose"] == "build.model"
        calls.append(messages)
        answer = {"title": "Net revenue", "javascript": code[len(calls) - 1], "examples": SAMPLES}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))])

    monkeypatch.setattr(metered, "llm", model)
    return calls


@mac
def test_founder_gets_checked_code_real_result_and_reusable_export(venture, monkeypatch, tmp_path):
    import os
    import subprocess

    from desktop_runtime import loop_checks, private_program
    client, vid, _ = venture
    base = f"/ventures/{vid}"
    calls = install(monkeypatch, ["return '0'", GOOD])

    def ask(text, nonce):
        reply = client.post(base + "/chat", json={"message": text, "idempotency_key": nonce})
        assert reply.status_code == 200, reply.text[:180]
        return reply.json()["body_md"]

    for _ in range(2):
        answer = ask(PROMPT, "same-private-program")
        assert "2628" in answer and "2/2" in answer and "node" in answer.lower(), answer
    assert len(calls) == 2 and "3451" not in str(calls) and "2628" not in str(calls)
    apps = client.get(base + "/model-apps").json()
    assert len(apps) == 1 and apps[0]["script"] and apps[0]["check"]["expected"] == "80"
    with ZipFile(io.BytesIO(client.get(base + "/model-apps/" + apps[0]["id"] + ".zip").content)) as archive:
        assert GOOD.encode() in archive.read("program.mjs")
        assert GOOD.encode() in archive.read("index.html")
        assert json.loads(archive.read("examples.json")) == SAMPLES
        assert all(b"3451" not in archive.read(path) for path in archive.namelist())
        assert archive.read("run.mjs").decode() == private_program.RUNNER
        assert b"node run.mjs" in archive.read("README.txt")
        for name in ("program.mjs", "run.mjs", "examples.json"):
            (tmp_path / name).write_bytes(archive.read(name))
    # Run the trusted fixture's exact downloaded files in a clean folder, without Supymem.
    for args, expected in (([], ["80", "0"]), (["one.csv"], "914")):
        (tmp_path / "one.csv").write_text("1005,91")
        result = subprocess.run(
            [loop_checks.node_binary(), "--permission", "--allow-fs-read=.", "--no-addons", "run.mjs", *args],
            cwd=tmp_path, env={"HOME": str(tmp_path), "PATH": os.defpath}, capture_output=True,
            check=True, timeout=8, text=True,
        )
        assert (result.stdout.strip() if args else json.loads(result.stdout)) == expected
    assert "153" in ask("Run my script again.\nInput:\n199,46", "same-code-new-input")
    mismatch = ask("Run my script again.\nInput:\n100,3\nExpected: 10", "bad-expected")
    assert "97" in mismatch and "10" in mismatch and "mismatch" in mismatch.lower()
    other = client.post(
        base + "/chat/conversations", json={"title": "New check", "idempotency_key": "other-check"}
    ).json()
    reply = client.post(base + "/chat", json={"message": "Run my script again.", "conversation_id": other["id"]})
    assert "no saved script" in reply.json()["body_md"]
    assert "first" in ask("Open my latest app.", "script-isnt-the-product")
    assert len(calls) == 2 and len(client.get(base + "/model-apps").json()) == 1


@mac
def test_two_wrong_drafts_stop_without_saving_or_charging_again(venture, monkeypatch):
    client, vid, _ = venture
    base = f"/ventures/{vid}"
    calls = install(monkeypatch, ["return '5'", "return '25'"])
    answer = client.post(base + "/chat", json={"message": PROMPT}).json()["body_md"]
    assert len(calls) == 2 and "stopped" in answer.lower() and "80" in answer and "25" in answer
    assert client.get(base + "/model-apps").json() == []


def test_local_calculation_stops_before_saving_a_failed_or_unreadable_result(venture, monkeypatch):
    from app.ventures.private_script import runtime
    from app.credits.errors import CreditsUnavailable
    from app.credits import metered

    client, vid, _ = venture
    base = f"/ventures/{vid}"

    def ask():
        return client.post(base + "/chat", json={"message": PROMPT}).json()["body_md"]

    calls = install(monkeypatch, [GOOD])
    monkeypatch.setattr(runtime, "available", lambda: False)
    assert "Mac desktop" in ask() and not calls
    monkeypatch.setattr(runtime, "available", lambda: True)
    values = iter([["80", "0"], ["2627"]])
    monkeypatch.setattr(runtime, "run", lambda *args, **kwargs: next(values))
    answer = ask()
    assert "Mismatch" in answer and "2627" in answer and "2628" in answer and len(calls) == 1

    async def unavailable(*args, **kwargs):
        raise CreditsUnavailable("provider unavailable")

    monkeypatch.setattr(metered, "llm", unavailable)
    assert "model connection" in ask()
    assert client.get(base + "/model-apps").json() == []


def test_cost_question_needs_one_draft_without_provider_tool_support(venture, monkeypatch):
    from app.chat import assistant
    from app.ventures.private_script import runtime

    client, vid, _ = venture
    base = f"/ventures/{vid}"
    calls = []
    runs = []
    formula = (
        "const [price,cost,fixed]=JSON.parse(input);"
        "return Math.ceil(fixed / (price-cost)) + ' accounts at $' + (price-cost) + ' per account'"
    )
    replies = iter([
        {"javascript": formula, "input": "[29,4,2201]", "answer": ""},
        {"javascript": "", "input": "", "answer": "What is your fixed cost per month? You earned $999."},
        {"javascript": formula, "input": "[29,4,2201]", "answer": "Try 88 accounts."},
        {"javascript": "return (", "input": "", "answer": ""},
    ])

    async def model(messages, **kwargs):
        assert not kwargs.get("tools")
        assert "javascript" in kwargs["response_schema"]["properties"]
        assert kwargs["single_attempt"]
        calls.append(messages[-1])
        return json.dumps(next(replies))

    original = runtime.run

    def run(code, values, **kwargs):
        runs.append((code, values))
        if sys.platform == "darwin":
            return original(code, values, **kwargs)
        if code == formula:
            return ["89 accounts at $25 per account"]
        raise runtime.ProgramError("Invalid result")

    monkeypatch.setattr(runtime, "available", lambda: True)
    monkeypatch.setattr(runtime, "run", run)
    monkeypatch.setattr(assistant, "_complete", model)

    def ask(text, key):
        response = client.post(base + "/chat", json={"message": text, "idempotency_key": key})
        assert response.status_code == 200, response.text[:180]
        return response.json()["body_md"]

    for _ in range(2):
        body = ask(QUESTION, "cost-check")
        assert "89 accounts" in body and "Calculated on this Mac" in body, body
        assert "$25 per account" in body and "amount unavailable" not in body, body
    for _ in range(2):
        latest = client.get(base + "/chat").json()["items"][-1]
        assert latest["kind"] == "desktop_result" and latest["body_md"] == body
    assert runs == [(formula, ["[29,4,2201]"])] and len(calls) == 1
    clarify = ask("If price is $29 and hosting costs $4 how many accounts cover all costs?", "clarify")
    assert "fixed cost" in clarify and "Calculated on this Mac" not in clarify and "$999" not in clarify
    for key in ("ambiguous", "invalid"):
        failed = ask(QUESTION, key)
        assert "couldn't" in failed and "88 accounts" not in failed and "Calculated on this Mac" not in failed
    assert len(calls) == 4 and len(runs) == 2
    assert client.get(base + "/model-apps").json() == []


@mac
def test_script_example_never_overwrites_personal_data(tmp_path):
    from pathlib import Path

    from tests.company_os_harness import load_company_os_app

    load_company_os_app()
    from app.api.model_apps import _document
    from app.ventures.private_script import Program
    from desktop_runtime.cu_browser.chrome import CHROME_BIN

    if not Path(CHROME_BIN).exists():
        pytest.skip("Requires Google Chrome for Mac")
    pw = pytest.importorskip("playwright.sync_api")
    path = tmp_path / "index.html"
    path.write_text(_document(Program(title="Net", javascript=GOOD, examples=SAMPLES).application()))
    with pw.sync_playwright() as api:
        context = api.chromium.launch_persistent_context(
            "", channel="chrome", chromium_sandbox=True, offline=True, timeout=15000
        )
        try:
            page = context.pages[0]
            page.goto(path.as_uri())
            app = page.frame_locator("iframe")
            data, result = app.locator("textarea"), app.locator("output")
            data.fill("55,8")
            app.get_by_role("button", name="Run").press("Enter")
            pw.expect(result).to_have_text("47")
            pw.expect(page.locator("#note")).to_have_text("Saved in this browser")
            for restore in (True, False):
                app.get_by_role("button", name="Use example").press("Enter")
                pw.expect(result).to_have_text("80")
                if restore:
                    app.get_by_role("button", name="Back to my data").press("Enter")
                else:
                    page.reload()
                pw.expect(data).to_have_value("55,8")
                pw.expect(result).to_have_text("47")
                pw.expect(data).to_be_editable()
        finally:
            context.close()
