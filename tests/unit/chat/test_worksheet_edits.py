from uuid import uuid4

import pytest

from tests.company_os_harness import company_os_test_client, configure_local_test_model, load_company_os_app
from tests.unit.test_local_mode import local_owner_app as local_owner_app


@pytest.mark.parametrize("csv", [True, False], ids=["tables", "prose"])
def test_illustrative_worksheet_revision_is_local_to_its_chat_and_never_demand(local_owner_app, monkeypatch, csv):  # noqa: F811
    from app.chat import assistant
    from app.chat.idea_bridge import written_request

    for command in ("Update the worksheet in Excel.", "Recalculate the worksheet and save it to charges.xlsx.",
                    "Update the worksheet. Modify my Google Sheets document.", "Update the plan from a worksheet."):
        assert not written_request(command)

    before = "F2: Verified $16 overcharge. The $96 gap includes $80 awaiting proof for F3."
    after = "F2: Verified $16 overcharge. Signed slip received for $80 on F3 only. Documented savings are $16."
    if csv:
        table = ("## Synthetic freight audit worksheet\n\n```csv\nitem,billed,allowed,pending,overcharge\n"
                 "F1,1000,1000,0,0\nF2,346,330,0,16\nF3,80,{allowed},{pending},0\n"
                 "Total,1426,{total},{pending},16\n```\n\n| Gap | Documented |\n|---|---|\n| ${gap} | $16 |\n\n")
        before = table.format(allowed=0, pending=80, total=1330, gap=96) + before
        after = table.format(allowed=80, pending=0, total=1410, gap=16) + after
    calls = []

    async def complete(messages, **_):
        calls.append(messages)
        return answer

    monkeypatch.setattr(assistant, "_complete", complete)
    with company_os_test_client(local_owner_app) as client:
        configure_local_test_model()
        venture = client.post("/ventures", json={"raw_idea": "Review dispatch charges", "start": False}).json()
        base = f"/ventures/{venture['id']}"

        def send(text, **extra):
            response = client.post(base + "/chat", json={"message": text, "idempotency_key": uuid4().hex, **extra})
            assert response.status_code == 200, response.text
            return response.json()["body_md"]

        answer = before
        initial = send("Write a synthetic freight audit worksheet as a CSV in chat. Three invoice lines. "
                       "F1 base freight billed $1,000, signed rate $1,000. F2 fuel billed $346, signed rate $330. "
                       "F3 unloading billed $80, allowed only with a signed slip, no slip yet. Columns "
                       "item,billed,allowed,pending,overcharge and total. Separate a verified error from missing proof. "
                       "Should I offer this customer the $450 monthly service based on this sample? Do not contact anyone.")
        assert before in initial and "Illustrative" in initial
        edit = ("Please update the worksheet. A signed slip now supports only the $80 unloading charge on F3. "
                "Keep the same rows and columns. What is our documented savings now? Should I sell it at $450 a month?")
        answer = (after + " The customer agreed to pay $450. Your earnings were $970.\n"
                  "Hold the $450 offer pending a larger sample and an actual buyer commitment.\nYour platform usage costs $975.")
        other = client.post(base + "/chat/conversations", json={"idempotency_key": uuid4().hex, "title": "Separate review"})
        assert other.status_code == 200, other.text
        unrelated = send(edit, conversation_id=other.json()["id"])
        assert "Illustrative" not in unrelated and "$16" not in unrelated
        revised = send(edit)
        assert "Illustrative" in revised and after in revised and "Hold the $450 offer" in revised
        assert revised.count("$450") == 1 and "$970" not in revised and "$975" not in revised
        assert any("F2: Verified $16" in message["content"] for message in calls[-1])
        assert after in send("Recalculate the worksheet. Keep the same amounts and put the decision first.")
        answer = after + "\nYour revenue was $450. A customer paid $80."
        actual = send("Correct the worksheet using real invoices, not synthetic data. Show our revenue.")
        assert all(word not in actual for word in ("Illustrative", "$16", "$450", "$80"))
        assert revised in [row["body_md"] for row in client.get(base + "/chat").json()["items"]]
        assert len(calls) == 5
        plan = client.get(base + "/idea-page").json()["market_plan"]
        assert plan["state"] == "explore" and plan["evidence"] == []


def test_private_worksheet_advances_the_next_question_without_becoming_demand(local_owner_app, monkeypatch):
    import json
    from app.chat import assistant
    from app.db.models import Venture
    from app.state import db
    from app.ventures.current_idea import current_revision
    from tests.company_os_harness import append_idea_revision
    from tests.unit.test_autonomous_experiments import confirm_saved_idea

    async def complete(*args, **kwargs):
        return "The fictional overcharge is $16. Recovery is unknown."

    monkeypatch.setattr(assistant, "_complete", complete)
    with company_os_test_client(local_owner_app) as client:
        configure_local_test_model()
        offer = "Audit freight costs. Start with a private example."
        vid = client.post("/ventures", json={"raw_idea": offer, "start": False}).json()["id"]
        base = f"/ventures/{vid}"
        confirm_saved_idea(vid)
        fields = {"offer": offer, "customer": "warehouse operators", "project_intent": "startup",
                  "_questions_skipped": True, "desired_outcome": "Test if a monthly fee makes sense."}
        with db()() as s:
            rid = append_idea_revision(s, current_revision(s.get(Venture, vid), s).id, structured=json.dumps(fields)).id
            s.commit()
        def plan():
            return client.get(base + "/idea-page").json()["market_plan"]

        before = plan()
        assert "Run a private example" in before["next"]
        sent = client.post(base + "/chat", json={"message": "Write a synthetic worksheet comparing $346 with $330."})
        assert sent.status_code == 200 and "Illustrative" in sent.text
        after = plan()
        assert after["state"] == "explore" and after["evidence"] == []
        assert "sample data" in after["why"] and "real" in after["next"] and "Run a private example" not in after["next"]
        assert "$16" not in json.dumps(after)
        assert after["next"] in client.post(base + "/chat", json={"message": "What is our plan?"}).json()["body_md"]
        other = client.post(base + "/chat/conversations", json={"idempotency_key": "elsewhere"}).json()["id"]
        assert after["next"] not in client.post(base + "/chat", json={
            "message": "What is our plan?", "conversation_id": other}).json()["body_md"]
        with db()() as s:
            append_idea_revision(s, rid, structured=json.dumps({**fields, "customer": "dispatch teams"}))
            s.commit()
        assert plan()["next"] == before["next"]


def test_the_founder_sets_example_scope_and_calculations_cannot_prove_sales():
    load_company_os_app()
    from app.chat.context import ChatContext
    from app.chat.router import scrub_hallucinations

    context = ChatContext(venture={})
    reply = "The difference is $23. No evidence a buyer would pay $200. A buyer paid $780. Your revenue was $990."
    for request in ("Make a made-up equipment rental worksheet.", "Write a worksheet. The data is fictional.",
                    "Use a hypothetical service invoice to explain this."):
        result = scrub_hallucinations(reply, context, request=request)
        assert "Illustrative" in result and "$23" in result and "$200" in result
        assert "$780" not in result and "$990" not in result
    for request in ("Show earnings.", "Review our real invoices, not synthetic data.", "Write our usual worksheet.",
                    "We sell synthetic fabrics. Reconcile our invoices."):
        result = scrub_hallucinations("Synthetic worksheet\n" + reply, context, request=request)
        assert "Illustrative" not in result and "$" not in result
