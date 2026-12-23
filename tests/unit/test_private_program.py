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
def test_founder_gets_checked_code_real_result_and_reusable_export(venture, monkeypatch):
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


def test_local_agent_gets_only_a_calculator_for_a_private_cost_question(venture, monkeypatch):
    from app.chat import agent, assistant
    from app.ventures.private_script import runtime
    from tests.unit.chat.test_agentic_tools import _resp

    client, vid, _ = venture
    base = f"/ventures/{vid}"
    turns = []
    runs = []
    formula = "const [price,cost,fixed]=JSON.parse(input);return String(Math.ceil(fixed / (price-cost)))"

    async def model(messages, **kwargs):
        assert [tool["function"]["name"] for tool in kwargs["tools"]] == ["calculate"]
        turns.append(messages[-1])
        if len(turns) == 1:
            return _resp(
                calls=[
                    ("web_search", {"query": "unexpected"}),
                    ("calculate", {"input": "[29,4,2201]", "javascript": formula}),
                ]
            )
        receipts = [message["content"] for message in messages if message["role"] == "tool"]
        assert len(receipts) == 2 and receipts[0] == "error: unavailable" and "89" in receipts[1]
        return _resp("You need 89 accounts at a $25 contribution per account.")

    original = runtime.run

    def run(code, values, **kwargs):
        runs.append((code, values))
        return original(code, values, **kwargs) if sys.platform == "darwin" else ["89"]

    monkeypatch.setattr(runtime, "available", lambda: True)
    monkeypatch.setattr(runtime, "run", run)
    monkeypatch.setattr(agent, "_estimate", lambda *args, **kwargs: 100)
    monkeypatch.setattr(assistant, "_complete", model)
    response = client.post(base + "/chat", json={"message": QUESTION, "idempotency_key": "cost-check"})
    assert response.status_code == 200, response.text[:180]
    body = response.json()["body_md"]
    assert "89 accounts" in body and "Calculated on this Mac" in body, body
    assert runs == [(formula, ["[29,4,2201]"])] and len(turns) == 2
    assert client.get(base + "/model-apps").json() == []
