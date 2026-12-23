"""A startup begun on this computer stays in its founder's private chat."""

import json

import pytest

from tests.integration.test_chat_first_idea_bridge import client as base_client  # noqa: F401
from tests.integration.test_intake_chat_api import confirm, preview, stub
from tests.unit.idea.test_founder_clarification import client as client


@pytest.fixture(autouse=True)
def local_environment(monkeypatch):
    monkeypatch.setenv("SUPYMEM_MODE", "local")


def test_first_proposal_and_start_stay_in_one_private_chat(client, monkeypatch):
    from app.api import model_apps
    from app.core import local_secrets
    from app.ventures import desktop
    from app.idea.agent import Clarification, Understanding
    from app.intake.smart import classify_fallback
    from app.state import reset_db_factory
    from tests.idea_fixtures import completion, install_provider, questions_completion
    from tests.security.test_durable_journey_boundary import run_queued

    monkeypatch.setattr(local_secrets, "_native_material", lambda **_: None)
    offer, customer = "SpecLens checks sample API requests against OpenAPI documents", "developer relations teams"
    text = f"Offer: {offer}\nAudience: {customer}"
    stub(monkeypatch, classify_fallback(text).to_dict())
    model = completion()
    model.choices[0].message.content = Clarification(case="know", action="proposal", confidence=0.95,
        message="Proposed private test: Check five sample requests against a mock schema. Stop if any mismatch is missed.",
        first_test_method="private_app",
        understanding=Understanding(offer=offer, customer=customer, problem="Examples drift from API specs")).model_dump_json()
    questions = questions_completion()
    questions.choices[0].message.content = json.dumps({"questions": [
        {"id": "Q1", "question": "Who has paid to check their API examples?", "options": ["A customer", "No one"]},
        {"id": "Q2", "question": "How do teams catch outdated examples today?", "options": ["Manually", "In CI"]}]})
    install_provider(monkeypatch, lambda messages, _: questions if "GStack" in messages[0]["content"] else model)
    proposal = preview(client, text)["proposal"]
    entry = confirm(client, proposal)
    assert confirm(client, proposal) == entry
    path = f"/ventures/{entry['venture_id']}/chat"

    def catalog():
        reply = client.get(path + "/conversations")
        assert reply.status_code == 200, reply.text
        return reply.json()

    first = catalog()
    default = first["default_conversation_id"]
    assert default != first["legacy_conversation_id"]
    assert [(row["id"], row["visibility"]) for row in first["items"]] == [(default, "private")]

    def history():
        saved = client.get(path, params={"conversation_id": default}).json()
        assert saved["conversation_id"] == default
        assert all(row["conversation_id"] == default for row in saved["items"])
        return saved["items"]

    def choose(message, action, *, label=None):
        button = next(item for item in message["actions"]
                      if item.get("action") == action and (label is None or item["label"] == label))
        result = client.post(path + "/confirm", json={"conversation_id": default,
            **({"message_id": message["id"]} if button.get("confirmation") else {}), "action": action,
            "payload": button.get("payload") or button.get("confirmation", {}).get("resulting_state") or {}})
        assert result.status_code == 200, result.text
        return result.json()

    founder = " ".join(row["body_md"] for row in history() if row["role"] == "user")
    assert offer in founder and customer in founder
    run_queued("idea.clarify_turn")
    ready = next(row for row in history() if row["kind"] == "idea_clarification_ready")
    assert any(button.get("action") == "idea.proposal.approve" for button in ready["actions"]), ready
    followup = choose(ready, "idea.proposal.approve", label="Review questions")
    assert followup["kind"] == "idea_clarification_pending"
    run_queued("idea.validate")
    rows = history()
    question = next(row for row in rows if row["kind"] == "idea_clarification_ready" and row["id"] != ready["id"])
    skip = next(button for button in question["actions"] if button.get("label") == "Skip the questions")
    assert skip["action"] == "chat.reply"
    ids = [row["id"] for row in rows]
    assert ids.index(ready["id"]) < ids.index(followup["id"]) < ids.index(question["id"])
    skipped = client.post(path, json={"conversation_id": default, "message": skip["payload"]["text"],
        "question_id": skip["payload"]["question_id"], "reply_to_question": True, "idempotency_key": "skip-startup"})
    assert skipped.status_code == 200, skipped.text
    started = choose(skipped.json(), "idea.confirm")
    assert started["body_md"]
    reset_db_factory()
    assert catalog()["default_conversation_id"] == default
    assert client.get(path).json()["conversation_id"] == default
    assert {ready["id"], question["id"], skipped.json()["id"], started["id"]} <= {row["id"] for row in history()}
    shared = first["legacy_conversation_id"]
    assert client.get(path, params={"conversation_id": shared}).json()["items"] == []

    def send(conversation_id, command):
        result = client.post(path, json={"conversation_id": conversation_id, "message": command,
            "idempotency_key": f"check-{conversation_id}-{command.split()[0]}"})
        assert result.status_code == 200, result.text
        return result.json()

    from tests.company_os_harness import founder_chat

    assert "Build a browser app" in send(default, "Test my app")["body_md"]
    opened = []
    with founder_chat(first):
        version = desktop.save_browser_app(entry["venture_id"], "SpecLens", "{}")
    monkeypatch.setattr(model_apps, "open_preview", lambda *args: opened.append(args))
    assert "SpecLens" in send(default, "Open my app")["body_md"]
    assert send(default, "Show my pilot status")["kind"] == "pilot_control"
    for request in ("Open my app", "Test my app", "Show my pilot status"):
        assert "private chat" in send(shared, request)["body_md"]
    assert opened == [(entry["venture_id"], version["id"])]


def test_existing_shared_archived_and_other_founders_stay_separate(client, monkeypatch):
    from app.chat.conversations import list_conversations, resolve
    from app.chat.store import append_message, list_messages
    from app.db.models import Venture
    from app.entry.service import add_venture
    from app.state import db
    from app.tenancy import bind
    from core.clock import utcnow

    made = client.post("/ventures", json={"raw_idea": "Check insurance renewals for procurement teams", "start": False})
    assert made.status_code == 201, made.text
    venture = made.json()
    vid, wid = venture["id"], venture["workspace_id"]
    path = f"/ventures/{vid}/chat"
    catalog = client.get(path + "/conversations").json()
    default, legacy = catalog["default_conversation_id"], catalog["legacy_conversation_id"]
    owner = catalog["actor_id"]
    with bind(workspace_id=wid, venture_id=vid, actor=owner):
        assert resolve(vid).id == default
        append_message(vid, role="user", body_md="A private question for our CFO", conversation_id=default)
        append_message(vid, role="user", body_md="A team question", conversation_id=legacy)
        assert resolve(vid, legacy).visibility == "legacy_shared"
        assert [m["body_md"] for m in list_messages(vid)] == ["A private question for our CFO"]
    with bind(workspace_id=wid, venture_id=vid, actor="usr_different"):
        with pytest.raises(ValueError, match="chat_conversation_not_found"):
            resolve(vid, default)
        assert resolve(vid).id == legacy
        assert default not in str(list_conversations(vid, current=default))
        assert [m["body_md"] for m in list_messages(vid)] == ["A team question"]

    archive = path + "/conversations/" + default
    assert client.patch(archive, json={"archived": True}).status_code == 200
    visible = client.get(path + "/conversations").json()
    assert "default_conversation_id" not in visible and default not in str(visible)
    assert client.get(path).json()["conversation_id"] == legacy
    archived = client.get(path + "/conversations", params={"archived": 1}).json()
    assert [item["id"] for item in archived["items"]] == [default]
    assert client.patch(archive, json={"archived": False}).status_code == 200
    assert client.get(path).json()["conversation_id"] == default

    # Simulate reopening a previously hosted venture with a real shared conversation.
    earlier = "ven_imported"
    with bind(workspace_id=wid, venture_id=earlier, actor=owner):
        with monkeypatch.context() as hosted:
            hosted.setenv("SUPYMEM_MODE", "hosted")
            now = utcnow()
            with db()() as session:
                add_venture(session, Venture(id=earlier, workspace_id=wid, name="Older records",
                    raw_idea="Team expense reports", stage="draft", created_at=now, updated_at=now), owner)
                session.commit()
            shared = append_message(earlier, role="user", body_md="A prior expense question")
            assert "default_conversation_id" not in list_conversations(earlier)
        assert resolve(earlier).visibility == "legacy_shared"
        assert resolve(earlier).id == shared["conversation_id"]
        assert [m["id"] for m in list_messages(earlier)] == [shared["id"]]
        assert "default_conversation_id" not in list_conversations(earlier)
