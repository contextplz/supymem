import json
from pathlib import Path
from types import SimpleNamespace

from tests.unit.test_local_mode import local_owner_app  # noqa: F401
from tests.unit.test_pilot import POLICY, drop, owner, records  # noqa: F401


def _send(venture, text, nonce):
    reply = venture.client.post(f"/ventures/{venture.id}/chat",
        json={"message": text, "conversation_id": venture.thread, "idempotency_key": nonce})
    assert reply.status_code == 200, reply.text[:320]
    return reply.json()


def test_prepare_in_chat_requires_review_and_keeps_human_results_separate(owner, monkeypatch):  # noqa: F811
    from app.chat import next_moves
    from app.chat.conversations import bind_conversation
    from app.credits import metered
    from app.db.models import Workspace
    from app.state import db
    from app.tenancy import bind

    with db()() as session:
        actor = session.get(Workspace, owner.wid).owner_id
    calls = []
    draft = {name: POLICY[name] for name in ("goal", "sample_size", "rules", "days")}

    async def model(messages, **options):
        calls.append((messages, options))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(draft)))])

    monkeypatch.setattr(metered, "llm", model)
    text = "Watch my pilot folder for a week. Four of five testers must finish alone and nobody can hit the wrong endpoint."
    proposed = _send(owner, text, "pilot-suggest")
    assert proposed["kind"] == "pilot_control", proposed["body_md"]
    assert proposed["citations"][0]["pilot"] == draft
    with bind(workspace_id=owner.wid, venture_id=owner.id, actor=actor):
        assert not next_moves.post(owner.id, conversation_id=owner.thread)
    assert owner.messages()[-1]["id"] == proposed["id"]
    assert owner.call()["state"] == "inactive"
    assert _send(owner, text, "pilot-suggest")["id"] == proposed["id"]
    assert len(calls) == 1 and calls[0][1]["venture_id"] == owner.id
    started = owner.start()
    drop(Path(started["folder"]), "first.json", records("trial", 4, 1))
    result = _send(owner, "Check my pilot results now", "pilot-check")
    assert "hold" in result["body_md"].lower(), result["body_md"]
    assert owner.call()["decision"] == "hold"
    status = _send(owner, "Show my pilot status", "pilot-status")
    assert "hold" in status["body_md"].lower()
    with bind(workspace_id=owner.wid, venture_id=owner.id, actor=actor), bind_conversation(owner.id, owner.thread):
        move = next_moves.compose(owner.id, requested=True)
    assert "Hold release" in move["body_md"]
    assert started["folder"] not in move["body_md"]
    assert [action["href"] for action in move["actions"]] == [f"/v/{owner.id}/builds#pilot"]
    with bind(workspace_id=owner.wid, venture_id=owner.id, actor=actor), bind_conversation(owner.id):
        assert "Hold release" not in next_moves.compose(owner.id, requested=True)["body_md"]
    assert len(owner.call()["history"]) == 1
    _send(owner, "Stop watching my pilot folder", "pilot-stop")
    assert owner.call()["state"] == "stopped"
    assert len(calls) == 1


def test_private_app_supersedes_generic_coding_signup(owner):  # noqa: F811
    from app.chat import build_moves
    from app.db.models import Workspace
    from app.state import db
    from app.tenancy import bind
    from app.ventures import desktop, stage

    with db()() as session:
        actor = session.get(Workspace, owner.wid).owner_id
    state = {"idea": {"confirmed": True}, "page": False}
    with bind(workspace_id=owner.wid, venture_id=owner.id, actor=actor):
        for passed in (False, True):
            desktop.save_browser_app(owner.id, "Private prototype", "{}", check={"verified": passed})
            move = build_moves.recommendation(owner.id, state)
            assert move["href"] == f"/v/{owner.id}/builds" + ("#pilot" if passed else "")
            assert "Private prototype" not in str(move)
            assert "coding tool" not in str(move).lower()
            progress = stage.get_stage(owner.id)
            assert progress["stage"] == "building"
            assert any(item.get("link") == f"/v/{owner.id}/builds" for item in progress["evidence"])


def test_simulated_pilot_preserves_practice_request_in_chat_and_next_step(owner, monkeypatch):  # noqa: F811
    from app.chat import pilot_control
    from app.chat.conversations import bind_conversation
    from app.credits import metered
    from app.db.models import Workspace
    from app.state import db
    from app.tenancy import bind

    async def model(*args, **kwargs):
        draft = {key: POLICY[key] for key in ("goal", "sample_size", "rules", "days")}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(draft)))])

    monkeypatch.setattr(metered, "llm", model)
    proposed = _send(owner, "Set up a simulated pilot for five teams. This is a rehearsal only.", "practice-draft")
    assert proposed["kind"] == "pilot_control"
    assert "rehearsal" in proposed["body_md"].lower() and owner.call()["state"] == "inactive"
    watch = owner.start(**proposed["citations"][0]["pilot"])
    assert watch["rehearsal"] and watch["daily_budget_usd"] == 0 and not watch["revise_id"]
    owner.call("trial", {"watch_id": watch["watch_id"], "rows": records("practice")})
    status = _send(owner, "Show my pilot results", "practice-status")
    assert "Rehearsal" in status["body_md"] and "5/5" in status["body_md"]
    with db()() as session:
        actor = session.get(Workspace, owner.wid).owner_id
    with bind(workspace_id=owner.wid, venture_id=owner.id, actor=actor), bind_conversation(owner.id, owner.thread):
        _, body = pilot_control.next_step(owner.id)
        assert "Rehearsal" in body and "real participants" in body
        assert "Observation practice" not in body and watch["folder"] not in body


def test_advice_only_prevents_preparing_a_pilot(owner, monkeypatch):  # noqa: F811
    from app.chat import assistant
    from app.credits import metered

    async def advice(messages, **kwargs):
        assert not kwargs.get("tools")
        return "Define a success criterion before watching."

    async def unexpected(*args, **kwargs):
        raise AssertionError("Advice must not prepare a watch")

    monkeypatch.setattr(assistant, "_complete", advice)
    monkeypatch.setattr(metered, "llm", unexpected)
    result = _send(owner, "Watch my pilot. Actually, advice only. What would you measure?", "advice")
    assert result["kind"] == "scenario_advice"
    assert "success criterion" in result["body_md"] and not result["actions"]
    assert owner.call()["state"] == "inactive"


def test_pilot_never_derives_private_revision_permission_from_a_model(owner, monkeypatch):  # noqa: F811
    from app.credits import metered

    async def model(*args, **kwargs):
        supplied = {**POLICY, "revise_id": "doc_arbitrary", "daily_budget_usd": 50}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(supplied)))])

    monkeypatch.setattr(metered, "llm", model)
    result = _send(owner, "Set up a pilot to check setup friction", "pilot-manual")
    assert result["kind"] == "pilot_control"
    assert "doc_arbitrary" not in str(result) and "daily_budget_usd" not in str(result)
    assert owner.call()["state"] == "inactive"


def test_pilot_watcher_does_not_replace_existing_notes_or_general_advice():
    from tests.company_os_harness import load_company_os_app
    load_company_os_app()
    from app.chat.pilot_control import command
    from app.tasks.pilot_evidence import is_rehearsal
    for goal in ("Simulate five new teams", "A simulated run", "Practice pilot", "Dry-run onboarding",
                 "Rehearsal for next week", "Check synthetic observations"):
        assert is_rehearsal(goal)
    for goal in ("Test a pilot with five people", "Try a flight simulator", "Use mock API examples",
                 "Do not simulate this trial", "No simulated participants", "Real users test a simulated API"):
        assert not is_rehearsal(goal)
    for text in ("Pilot result: Four users replied.", "Should we stop the pilot?",
                 "Don't stop watching my pilot", "Start a paid pilot with Acme",
                 'She said "check my pilot results"', "Open my pilot folder later", "Stop the simulated pilot"):
        assert command(text) is None, text
    assert command("Please check the pilot folder.") == "check"
    assert command("Can you watch my pilot results?") == "prepare"
    assert command("Fix onboarding. Watch my pilot folder this week. Keep it private.") == "prepare"
