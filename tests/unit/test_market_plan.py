import json
from types import SimpleNamespace

import pytest
from tests.unit.test_local_mode import local_owner_app  # noqa: F401

pytestmark = pytest.mark.usefixtures("local_owner_app")


def result(name, rate, **extra):
    from core.clock import utcnow
    spec = dict(venture_id="v", id=name, runner="observe", metric="booking_rate", min_sample=20,
                success_threshold={"op": ">=", "value": .2}, failure_threshold={"op": "<", "value": .05})
    outcome = "supported" if rate >= .2 else "refuted"
    ctx = dict(runner="system", spec=spec, result=dict(outcome=outcome, measured={"events": 20, "booking_rate": rate},
                                                       response_window_open=False))
    ctx.update(extra)
    return SimpleNamespace(id=name, venture_id="v", hypothesis=name, ended_at=utcnow(), started_at=None,
                           context=json.dumps(ctx), state="concluded", metric="", outcome=outcome)


def test_market_course_changes_only_with_measured_results():
    from app.ventures.market_plan import decide
    failed, worked = result("agency audit", 0), result("paid diagnostic", .25)
    assert decide("v", [])["state"] == "explore"
    assert decide("v", [failed])["state"] == "hold"
    assert decide("v", [worked])["state"] == "continue"
    plan = decide("v", [failed, worked])
    assert plan["state"] == "pivot"
    assert "paid diagnostic" in plan["plan"]
    assert "agency audit" in plan["why"]
    assert len(plan["evidence"]) == 2
    assert decide("v", [worked, result("paid diagnostic", 0)])["state"] == "hold"


@pytest.mark.parametrize("case", ["sample", "immature", "small", "desk", "reported", "wrong_direction", "mismatch", "missing"])
def test_weak_or_wrong_evidence_cannot_drive_a_switch(case):
    from app.ventures.market_plan import decide
    row = result("offer", .25)
    ctx = json.loads(row.context)
    if case == "sample":
        ctx["sample"] = True
    elif case == "immature":
        ctx["result"]["response_window_open"] = True
    elif case == "small":
        ctx["result"]["measured"]["events"] = 1
    elif case == "desk":
        ctx["spec"]["runner"] = "scan"
    elif case == "reported":
        ctx["runner"] = "founder"
    elif case == "wrong_direction":
        ctx["spec"]["direction"] = "previous"
    elif case == "mismatch":
        ctx["result"]["measured"]["booking_rate"] = 0
    else:
        ctx["result"] = {}
    row.context = json.dumps(ctx)
    assert decide("v", [result("old", 0), row])["state"] == "hold"


def test_explicit_pivot_is_not_a_question_or_a_quote():
    from app.chat.idea_corrections import parse
    assert parse("Pivot our audience to small law firms because agencies declined.") == {"customer": "small law firms"}
    assert parse("Pivot to independent estate agencies because I want to explore a different market.") == {
        "customer": "independent estate agencies"}
    assert parse("Pivot to startup founders in London.") == {"customer": "startup founders in London"}
    assert parse("Pivot to a service for tax lawyers.") == {"offer": "a service for tax lawyers"}
    assert parse("Pivot to a paid intake audit.") == {"offer": "a paid intake audit"}
    for text in ("Pivot to independent estate agencies later, not now", "Pivot to something else", "Should we pivot to free reports?", "Don’t pivot to free reports", "They said pivot to free reports"):
        assert not parse(text)


def test_plan_in_chat_tracks_the_same_idea_and_explicit_pivot(local_owner_app, monkeypatch):  # noqa: F811
    from uuid import uuid4
    from tests.company_os_harness import company_os_test_client
    from app.db.supymem_models import IdeaRevision, IdeaSession
    from app.state import db
    from core.clock import utcnow

    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        venture = client.post("/ventures", json={"raw_idea": "Check invoices for agencies", "start": False}).json()
        vid, wid = venture["id"], venture["workspace_id"]
        now = utcnow()
        with db()() as s:
            s.add(IdeaSession(id="sid", workspace_id=wid, venture_id=vid, case="know", state="reviewing",
                              current_revision_id="rev", created_at=now, updated_at=now))
            s.flush()
            s.add(IdeaRevision(id="rev", session_id="sid", workspace_id=wid, venture_id=vid, rev=1,
                source="agent", summary="Check invoices for agencies", created_at=now,
                structured=json.dumps({"offer": "Check invoices", "customer": "design agencies"})))
            s.commit()
        def send(text):
            r = client.post(f"/ventures/{vid}/chat", json={"message": text, "idempotency_key": uuid4().hex})
            assert r.status_code == 200, r.text
            return r.json()["body_md"]
        before = client.get(f"/ventures/{vid}/idea-page").json()
        assert before["market_plan"]["plan"] in send("What’s our plan?")
        from app.db.supymem_models import Experiment
        from app.experiments import ledger
        from app.tasks.founder_review import evidence
        task = SimpleNamespace(venture_id=vid, workspace_id=wid, id="test-review", actor_id="test-owner")
        with db()() as s:
            for name, rate in (("Free report", 0), ("Paid audit", .25)):
                row = result(name, rate)
                ctx = json.loads(row.context)
                ctx["spec"].update(venture_id=vid, direction="rev")
                s.add(Experiment(id=name, workspace_id=wid, venture_id=vid, state="concluded", kind=ledger.KIND,
                    hypothesis=name, ended_at=row.ended_at, context=json.dumps(ctx), outcome=row.outcome))
            s.commit()
            priority = evidence(s, task)["market_plan"]
        assert priority["state"] == "pivot"
        assert priority == client.get(f"/ventures/{vid}/idea-page").json()["market_plan"]
        assert priority["plan"] in send("Why this plan?")
        assert priority["plan"] in send("Show our current market plan")
        import asyncio
        from app.chat import experiments

        prompts = []
        async def design(system, user, *args, **kwargs):
            prompts.append(user)
            return None

        with monkeypatch.context() as m:
            m.setattr(experiments, "_llm_json", design)
            m.setattr(experiments, "_idea_gate", lambda *_: None)
            m.setattr(experiments, "_experiment_snapshot", lambda *_: {})
            asyncio.run(experiments.execute(vid, "experiment.start", {"text": "Design a test."}, None))
        assert prompts and priority["plan"] in prompts[0]
        send("Pivot our audience to small law firms because agencies declined.")
        after = client.get(f"/ventures/{vid}/idea-page").json()
        current = next(item for item in after["history"] if item["current"])
        assert after["market_plan"]["state"] == "explore"
        assert "small law firms" in current["summary"]
        with db()() as s:
            assert "small law firms" in evidence(s, task)["idea"]
        assert "agencies declined" in current["reason"]
        brief = send("What’s our plan and why?")
        assert brief.index("**Plan**") < brief.index("**Current idea**") and brief.count(current["summary"]) == 1
        assert "Recent changes" not in brief
        history = send("Why did we pivot?")
        assert current["reason"] in history and history.count(current["summary"]) == 1


@pytest.mark.parametrize("change", [
    {"icp": {"who": "A different audience"}},
    {"success_threshold": {"op": ">=", "value": .1}},
    {"sample_unit": "downloads"},
    {"metric": ["broken"]},
])
def test_unrelated_or_corrupt_results_do_not_drive_a_pivot(change):
    from app.ventures.market_plan import decide
    alternative = result("alternative", .25)
    context = json.loads(alternative.context)
    context["spec"].update(change)
    alternative.context = json.dumps(context)
    assert decide("v", [result("original", 0), alternative])["state"] != "pivot"


def test_show_actual_rate_and_success_rule_and_reject_impossible_rates():
    from app.ventures.market_plan import decide
    assert decide("v", [result("impossible", 1.2)])["state"] == "explore"
    line = decide("v", [result("new", .25)])["evidence"][0]["text"]
    assert "25%" in line and "20%" in line and "20 events" in line


def test_split_test_uses_qualified_replies_for_the_decision():
    from app.ventures.market_plan import decide
    row = result("two messages", .25)
    ctx = json.loads(row.context)
    ctx["spec"].update(runner="outreach_split", metric="reply_rate_ratio",
        success_threshold=dict(metric="qualified_reply_rate_ratio", op=">=", value=1.5),
        failure_threshold=dict(metric="qualified_reply_rate_ratio", op="<", value=1.5))
    ctx["result"]["measured"].update(reply_rate_ratio=1.1, qualified_reply_rate_ratio=2)
    row.context = json.dumps(ctx)
    line = decide("v", [row])["evidence"][0]["text"]
    assert "qualified reply rate ratio" in line and "1.5" in line and "1.1" not in line


def test_public_search_discloses_counts_without_treating_hits_as_customers():
    from app.ventures.market_plan import decide
    scan = result("Do buyers complain?", 0)
    ctx = json.loads(scan.context)
    ctx["spec"].update(runner="scan", metric="qualifying_complaints")
    ctx["result"].update(outcome="inconclusive",
                         measured={"qualifying_complaints": 0, "events": 0, "retrieved_sources": 20})
    scan.outcome = "inconclusive"
    scan.context = json.dumps(ctx)
    plan = decide("v", [scan])
    assert plan["state"] == "explore"
    line = plan["evidence"][0]["text"]
    assert "0 qualifying complaints" in line and "20 search results" in line
    assert "20 customers" not in line


def test_question_language_keeps_action_requests_out_of_plan_readback():
    from app.ventures.market_plan import _QUESTION
    for text in ("Show our current market plan", "What’s the market plan?", "Why this plan?",
                 "What influenced this plan?", "Why did you change course?",
                 "What is the plan and why?", "Show me the pivot history"):
        assert _QUESTION.fullmatch(text), text
    for text in ("What's next?", "What is the plan for our other company?", "Show the plan and publish it",
                 "Pivot to consulting", "Update the market plan"):
        assert not _QUESTION.fullmatch(text)


@pytest.mark.parametrize("count,matches,expected", [
    (2, 0, "incomplete"), (4, 0, "incomplete"), (5, 0, "stop"), (5, 1, "incomplete"),
    (5, 2, "incomplete"), (6, 0, "stop"), (6, 2, "costs"),
])
def test_website_decision_obeys_stop_rule_without_claiming_demand(count, matches, expected):
    from app.ventures.market_plan import decide
    signal = ("Check 6 public websites of Independent commercial printing companies in the UK with 5-30 employees "
              "for the phrase “Request a quote”. Stop if fewer than 2 sites qualify.")
    scan = result(signal, 0)
    ctx = json.loads(scan.context)
    ctx["spec"].update(runner="scan", metric="phrase_matches", min_sample=6,
                       success_threshold={"op": ">=", "value": 2}, failure_threshold={"op": "<", "value": 2})
    ctx["result"].update(outcome="inconclusive", measured={"phrase_matches": matches, "events": count})
    scan.context, scan.outcome = json.dumps(ctx), "inconclusive"
    plan = decide("v", [scan])
    assert plan["state"] == "explore" and expected in plan["plan"].lower()
    assert "demand" in plan["why"]
    if count == 5 and matches == 0:
        assert "at most 1" in plan["why"] and "more distinct" not in plan["next"]
    assert "title or excerpt" in plan["why"]
    assert "Request a quote" in plan["evidence"][0]["text"]
    assert "Stop if fewer" not in plan["evidence"][0]["text"]
    assert "title or excerpt" not in plan["evidence"][0]["text"]


def test_private_chat_schedules_pauses_and_resumes_one_founder_review(local_owner_app):  # noqa: F811
    from uuid import uuid4
    from tests.company_os_harness import company_os_test_client, configure_local_test_model
    from app.core.local_secrets import update_settings

    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        configure_local_test_model()
        update_settings("capabilities", {"routines": True, "background_work": True, "content": True}, {})
        venture = client.post("/ventures", json={"raw_idea": "Check invoices for agencies", "start": False}).json()
        root = f"/ventures/{venture['id']}"
        chat = client.post(root + "/chat/conversations", json={"idempotency_key": uuid4().hex}).json()

        def send(message):
            response = client.post(root + "/chat", json={"message": message,
                "conversation_id": chat["id"], "idempotency_key": uuid4().hex})
            assert response.status_code == 200, response.text
            return response.json()["body_md"]

        assert "routine is saved" in send("Every morning run a founder review.")
        assert "routine is paused" in send("Pause my daily founder review.")
        assert "Next run" in send("Resume my founder review.")
        assert send("List my routines").count("Private founder review") == 1


def test_observations_without_a_stop_rule_cannot_validate_a_business():
    from app.ventures.market_plan import decide

    row = result("Published prices", 0)
    ctx = json.loads(row.context)
    ctx["spec"] = dict(runner="scan", metric="signal_matches", min_sample=6)
    ctx["result"] = dict(outcome="inconclusive", measured={"events": 6, "signal_matches": 5})
    row.context, row.outcome = json.dumps(ctx), "inconclusive"
    plan = decide("v", [row])
    assert plan["state"] == "explore" and "5 of 6" in plan["why"]
    assert "stop rule" in plan["next"]
