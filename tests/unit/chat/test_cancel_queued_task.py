from datetime import timedelta
from uuid import uuid4

import pytest
from tests.company_os_harness import company_os_test_client, configure_local_test_model, founder_chat
from tests.unit.test_local_mode import local_owner_app  # noqa: F401


@pytest.fixture
def owner(local_owner_app):  # noqa: F811
    with company_os_test_client(local_owner_app) as client:
        configure_local_test_model()
        venture = client.post("/ventures", json={"raw_idea": "Check shipment bills", "start": False}).json()
        base = "/ventures/" + venture["id"]
        chats = client.get(base + "/chat/conversations").json()

        def send(text, *, key=None, conversation=None):
            reply = client.post(base + "/chat", json={"message": text, "idempotency_key": key or uuid4().hex,
                "conversation_id": conversation or chats["default_conversation_id"]})
            assert reply.status_code == 200, reply.text
            return reply.json()

        yield client, venture, chats, send


def test_cancel_one_queued_item_and_refuse_its_old_run_button(owner):
    from app.chat.store import append_message
    from app.planning import store

    client, venture, chats, send = owner
    vid = venture["id"]
    title = "Open the latest worksheet in Numbers"
    target = store.enqueue_task(vid, {"title": title})
    other = store.enqueue_task(vid, {"title": title + " tomorrow", "detail": title})
    second = client.post("/ventures", json={"raw_idea": "Estimate rental charges", "start": False}).json()["id"]
    foreign = store.enqueue_task(second, {"title": title})
    cards = {}
    with founder_chat(chats):
        for task, kind in ((target, "next_up"), (other, "text")):
            card = append_message(vid, role="assistant", kind=kind, body_md=task["title"], actions=[
                {"name": "task.run", "action": "task.run", "label": "Run now", "task_id": task["id"]},
            ])
            cards[card["id"]] = card["body_md"]

    def offered_tasks():
        history = client.get(f"/ventures/{vid}/chat").json()
        assert {row["id"]: row["body_md"] for row in history["items"] if row["id"] in cards} == cards
        return {action["task_id"] for row in history["items"] for action in row["actions"]
                if action.get("action") == "task.run"}

    assert offered_tasks() == {target["id"], other["id"]}
    command = f'Cancel the task "{title}"'
    stopped = send(command, key="one-specific-stop")
    assert title in stopped["body_md"] and "stopped" in stopped["body_md"].lower(), stopped["body_md"]
    assert offered_tasks() == {other["id"]}
    task = store.get_task(vid, target["id"])
    assert task["status"] == "dismissed" and not task["runnable"]
    assert store.task_was_cancelled(target["id"]) == "founder_cancel"
    retry = client.post(f"/ventures/{vid}/tasks/{target['id']}/run", json={})
    assert retry.status_code == 409, retry.text
    assert store.get_task(vid, target["id"])["status"] == "dismissed"
    assert store.get_task(vid, other["id"])["status"] == store.get_task(second, foreign["id"])["status"] == "open"
    replacement = store.enqueue_task(vid, {"title": title})
    assert send(command, key="one-specific-stop")["id"] == stopped["id"]
    assert store.get_task(vid, replacement["id"])["status"] == "open"
    assert offered_tasks() == {other["id"]}
    assert store.founder_constraints(vid) == []


def test_quoted_work_words_are_data_and_never_select_a_broader_stop(owner):
    from app.planning import store

    _, venture, _, send = owner
    vid = venture["id"]
    other = store.enqueue_task(vid, {"title": "Review general research", "runnable": True})
    for title in ("Research and compare bids", "Check the supplier proposal?"):
        task = store.enqueue_task(vid, {"title": title})
        reply = send(f'Cancel the task "{title}"')
        assert title in reply["body_md"] and store.get_task(vid, task["id"])["status"] == "dismissed", reply
    assert store.cancel_matching_work(vid, 'Cancel the task "Research"') == []
    assert store.get_task(vid, other["id"])["status"] == "open"
    assert store.founder_constraints(vid) == []


def test_missing_or_ambiguous_title_cannot_cancel_related_tasks(owner):
    from app.db.task_models import Task
    from app.planning import store
    from app.state import db
    from core.clock import utcnow

    _, venture, chats, send = owner
    vid = venture["id"]
    title = "Research local carriers"
    for fingerprint in ("first", "second"):
        store.enqueue_task(vid, {"title": title, "fingerprint": fingerprint})
    missing = send('Cancel the task "Research local"')["body_md"]
    assert "Research local" in missing and "no active" in missing.lower(), missing
    ambiguous = send(f"Please cancel the task “{title}”.")["body_md"]
    assert title in ambiguous and "2" in ambiguous, ambiguous
    assert len(store.list_open_tasks(vid)) == 2
    now = utcnow()
    with db()() as session:
        session.add(Task(id="scheduled", workspace_id=venture["workspace_id"], venture_id=vid,
            owner_person_id=chats["actor_id"], title=title, goal="Different goal", state="paused",
            created_at=now, updated_at=now, deadline_at=now + timedelta(days=1)))
        session.commit()
    mixed = send(f'Stop task "{title}"')["body_md"]
    assert "3" in mixed and title in mixed, mixed
    with db()() as session:
        assert session.get(Task, "scheduled").state == "paused"
    assert len(store.list_open_tasks(vid)) == 2
    assert store.founder_constraints(vid) == []
