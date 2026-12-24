"""Real local pilot watcher, jobs, private conversation and Idea. No live model calls."""
import asyncio
import csv
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from tests.company_os_harness import company_os_test_client
from tests.unit.test_local_mode import local_owner_app  # noqa: F401

POLICY = {
    "goal": "Fix onboarding for API teams",
    "sample_size": 5,
    "rules": [{"field": "finished_alone", "op": ">=", "value": 4},
              {"field": "wrong_endpoint", "op": "<=", "value": 0}],
    "days": 7,
    "daily_budget_usd": 0,
}


def records(label, alone=5, errors=0):
    return [{"id": f"{label}-{i}", "evidence": f"Observation {label} at 0:{20 + i}",
             "finished_alone": i < alone, "wrong_endpoint": i < errors} for i in range(5)]


def drop(folder, filename, rows):
    path = folder / filename
    if filename.endswith(".json"):
        path.write_text(json.dumps(rows), encoding="utf-8")
    else:
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return path


@pytest.fixture
def owner(local_owner_app):  # noqa: F811
    from app.core.local_secrets import update_settings

    update_settings("capabilities", {"background_work": True}, {})
    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        data = client.post("/ventures", json={"raw_idea": "Tools for API teams", "start": False}).json()
        venture = "/ventures/" + data["id"]
        thread = client.post(venture + "/chat/conversations", json={"idempotency_key": "pilot-review"}).json()["id"]

        def call(action="", config=None):
            path = venture + "/pilot"
            response = client.post(f"{path}/{action}", json=config) if action else client.get(path)
            assert response.status_code == 200, response.text
            return response.json()

        def start(**kwargs):
            return call("start", {**POLICY, "conversation_id": thread, **kwargs})

        def messages():
            return client.get(venture + "/chat", params={"conversation_id": thread}).json()["items"]

        yield SimpleNamespace(id=data["id"], wid=data["workspace_id"], client=client, path=venture + "/pilot",
                              call=call, start=start, thread=thread, messages=messages)


def worker(kind, *, canceled=False):
    from app.core.jobs import JobStatus, lease
    from app.db.models import Job
    from app.state import db
    from app.worker import handlers, main

    handlers.install_default_handlers()
    with db()() as session:
        job, = lease(session, "pilot-worker", kinds=[kind], n=1)
        session.commit()
    asyncio.run(main._run_one(db(), job, set()))
    with db()() as session:
        saved = session.get(Job, job.id)
        assert saved.status == (JobStatus.CANCELLED.value if canceled else "succeeded"), saved.last_error


def tick(offset):
    from app.state import db
    from app.tasks.scheduler import run_due
    from core.clock import utcnow

    with db()() as session:
        run_due(session, now=utcnow() + timedelta(minutes=offset))
        session.commit()


def test_a_watch_uses_the_next_worker_pass_even_if_less_than_a_minute_elapsed(owner):
    """Local workers can wake after 48s. A second timer must not skip that pass."""
    from app.db.models import Job
    from app.state import db

    approved = owner.start()
    tick(0)
    drop(Path(approved["folder"]), "early.csv", records("early", 4))
    tick(48 / 60)
    tick(54 / 60)  # Restart before the first job has run.
    with db()() as session:
        assert len(session.scalars(select(Job.id).where(Job.kind == "pilot.check")).all()) == 1
    worker("pilot.check")
    assert owner.call()["decision"] == "pass"
    assert len(owner.messages()) == 1


def test_embedded_worker_picks_up_a_file_added_while_the_app_was_closed(local_owner_app, monkeypatch):  # noqa: F811
    """Start a new API and its actual local scheduler. No check button, manual lease, or model."""
    from app import main, state
    from app.core.local_secrets import update_settings
    from app.worker import main as worker_main

    update_settings("capabilities", {"background_work": True}, {})
    monkeypatch.setattr("desktop_runtime.agent_status.start_probes", lambda: None)
    with company_os_test_client(local_owner_app) as client:
        data = client.post("/ventures", json={"raw_idea": "Subscription invoice checker", "start": False}).json()
        path = "/ventures/" + data["id"] + "/pilot"
        pilot = client.post(path + "/start", json=POLICY).json()
    drop(Path(pilot["folder"]), "overnight.json", records("overnight", 3, 2))
    state.reset_db_factory()
    monkeypatch.setenv("SUPYMEM_SINGLE_PROCESS", "1")
    monkeypatch.setattr(worker_main, "POLL_S", 0.05)
    with company_os_test_client(main.create_app()) as client:
        deadline = time.monotonic() + 15
        while (current := client.get(path).json())["decision"] == "waiting" and time.monotonic() < deadline:
            time.sleep(0.05)
        assert current["watch_id"] == pilot["watch_id"] and current["decision"] == "hold"
        assert len(current["history"]) == 1
        thread = client.get(f"/ventures/{data['id']}/chat", params={"conversation_id": pilot["conversation_id"]})
        messages = thread.json()["items"]
        assert len(messages) == 1 and "overnight.json" in messages[0]["body_md"]


def test_pilot_budget_uses_the_approved_local_day_and_keeps_current_reservations(owner, private_app):
    from app.db.models import Person, Workspace
    from app.db.task_models import Task
    from app.state import db
    from app.tasks.pilot import _remaining

    with db()() as session:
        session.get(Person, session.get(Workspace, owner.wid).owner_id).timezone = "Asia/Kolkata"
        session.commit()
    key = owner.start(daily_budget_usd=2, revise_id="doc_first")["watch_id"]
    midnight = datetime(2026, 12, 23, 18, 30, tzinfo=UTC)
    previous = midnight - timedelta(seconds=1)
    run = SimpleNamespace(started_at=previous, finished_at=previous, cost_micro=600_000,
                          reserved_cost_micro=0, state="completed")
    with db()() as session:
        task = session.get(Task, key)
        assert _remaining(task, [run], previous) == 1_400_000
        assert _remaining(task, [run], midnight) == 2_000_000
        run.state, run.finished_at, run.reserved_cost_micro = "working", None, 250_000
        assert _remaining(task, [run], midnight) == 1_150_000


def test_private_pilot_changes_direction_on_regression_without_pooling_or_replaying(owner):
    from app.db.models import Venture
    from app.state import db
    from app.ventures.market_plan import current

    assert owner.call()["state"] == "inactive"
    approved = owner.start()
    assert approved["state"] == "watching" and approved["decision"] == "waiting"
    assert owner.start()["expires_at"] == approved["expires_at"]
    folder = Path(approved["folder"])
    assert folder.is_dir()
    original = records("original", 3, 2)
    drop(folder, "guide.json", original)
    tick(1)
    worker("pilot.check")
    result = owner.call()
    assert result["decision"] == "hold" and result["history"][0]["counts"] == {"finished_alone": 3, "wrong_endpoint": 2}
    assert len(owner.messages()) == 1
    drop(folder, "reordered.csv", list(reversed(original)))
    assert owner.call("check") == owner.call()
    assert len(owner.messages()) == 1 and len(owner.call()["history"]) == 1, (
        [item["body_md"] for item in owner.messages()], owner.call()["history"])
    drop(folder, "revision.csv", records("rewrite"))
    assert owner.call("check")["decision"] == "pass"
    drop(folder, "stress.json", records("stress", 4, 1))
    tick(4)
    worker("pilot.check")
    result = owner.call()
    assert [trial["decision"] for trial in result["history"]] == ["hold", "pass", "hold"]
    assert result["history"][0]["regression"] is True
    assert len(owner.messages()) == 3 and "stress.json" in owner.messages()[-1]["body_md"]
    with db()() as session:
        plan = current(session, session.get(Venture, owner.id))
        assert plan["state"] == "hold" and "4/5" in plan["why"] and "1/5" in plan["why"]
        assert plan["evidence"][0]["href"] == f"/v/{owner.id}/builds#pilot"
    tick(6)
    assert owner.call()["history"] == result["history"]
    assert owner.call("stop")["state"] == "stopped"
    drop(folder, "later.json", records("later"))
    tick(7)
    assert owner.call()["history"] == result["history"]
    assert len(owner.messages()) == 3


def test_failed_trial_requires_fresh_evidence_after_pause_or_replacement(owner):
    from app.db.models import Venture
    from app.state import db
    from app.ventures.market_plan import current

    def plan():
        with db()() as session:
            return current(session, session.get(Venture, owner.id))

    watch = owner.start()
    trial = {"watch_id": watch["watch_id"], "rows": records("original", 3, 2)}
    assert owner.call("trial", trial)["decision"] == "hold"
    assert owner.client.post(f"/ventures/{owner.id}/pause").status_code == 200
    assert owner.call()["state"] == "paused"
    drop(Path(watch["folder"]), "changed.json", records("original"))
    tick(1)
    assert owner.call("check")["decision"] == "hold"
    assert owner.client.post(f"/ventures/{owner.id}/resume").status_code == 200
    assert owner.call("check")["decision"] == "incomplete"
    assert plan()["state"] == "hold"
    owner.call("stop")
    new = owner.start()
    assert not new["history"] and plan()["state"] == "hold"
    recycled = {"watch_id": new["watch_id"], "rows": [records("original")[0], *records("partial")[1:]]}
    assert owner.client.post(owner.path + "/trial", json=recycled).status_code == 422
    fresh = {"watch_id": new["watch_id"], "rows": records("fresh")}
    assert owner.call("trial", fresh)["decision"] == "pass"
    assert "private until you approve" in plan()["next"]


def test_rehearsal_counts_never_advance_customer_evidence_or_clear_a_hold(owner):
    from app.db.models import Venture
    from app.state import db
    from app.tasks import pilot
    from app.ventures.market_plan import current

    def run(goal, label, completed):
        watch = owner.start(goal=goal)
        result = owner.call("trial", {"watch_id": watch["watch_id"], "rows": records(label, completed)})
        owner.call("stop")
        return result

    def plan():
        with db()() as session:
            return current(session, session.get(Venture, owner.id))

    simulated = run("Simulate five new developer teams completing setup", "practice", 5)
    assert simulated["rehearsal"] and simulated["decision"] == "pass"
    trial, = simulated["history"]
    assert trial["rehearsal"] and trial["counts"] == {"finished_alone": 5, "wrong_endpoint": 0}
    assert "Rehearsal" in owner.messages()[-1]["body_md"] and "5/5" in owner.messages()[-1]["body_md"]
    result = plan()
    assert result["state"] == "explore" and not result["evidence"]
    assert "Rehearsal" in result["why"] and "5/5" in result["why"]
    assert "real participants" in result["next"]
    run("Simulate five teams", "stress", 2)
    missed = plan()
    assert missed["state"] == "explore" and not missed["evidence"]
    assert "missed target" in missed["next"] and "2/5" in missed["why"]
    with db()() as session:
        venture = session.get(Venture, owner.id)
        for state in ("hold", "pivot"):
            prior = {**result, "why": "Buyer feedback.", "state": state, "next": "Check a different offer."}
            updated = pilot.apply_to_plan(session, venture, "", prior)
            assert updated["state"] == state and updated["next"] == prior["next"]
            assert updated["why"].startswith(prior["why"])

    real = owner.start(goal="Test the onboarding pilot with five teams")
    assert not real["rehearsal"]
    # Reclassifying the same fictional notes cannot turn them into a customer result.
    reused = {"watch_id": real["watch_id"], "rows": records("practice")}
    assert owner.client.post(owner.path + "/trial", json=reused).status_code == 422
    assert owner.call("trial", {**reused, "rows": records("real", 2)})["decision"] == "hold"
    owner.call("stop")
    run("Dry run for next week's onboarding", "dry", 5)
    held = plan()
    assert held["state"] == "hold" and "Rehearsal" in held["why"]
    assert len(held["evidence"]) == 1 and "2/5" in held["evidence"][0]["text"]
    assert "5/5" not in held["evidence"][0]["text"]
    with db()() as session:
        for state in ("hold", "pivot"):
            prior = {**held, "why": "Buyer feedback.", "state": state, "next": "Change pricing.", "evidence": []}
            combined = pilot.apply_to_plan(session, session.get(Venture, owner.id), "", prior)
            assert combined["state"] == state and combined["next"] == prior["next"]
            assert combined["why"].startswith(prior["why"]) and "Rehearsal" in combined["why"]
            assert combined["evidence"] == held["evidence"]
    run("Customers test setup using a flight simulator", "new-customer", 5)
    assert plan()["state"] == "continue" and "Rehearsal" not in plan()["why"]


def test_missing_evidence_does_not_become_a_pass_or_trigger_a_paid_fix(owner):
    approved = owner.start()
    folder = Path(approved["folder"])
    rows = records("bad")
    rows[-1].pop("evidence")
    drop(folder, "missing.json", rows)
    report = owner.call("check")
    assert report["decision"] == "incomplete"
    assert "evidence" in report["history"][0]["summary"]
    assert report["history"][0]["revision_status"] == "none"
    duplicate = records("same")
    duplicate[-1] = duplicate[0]
    drop(folder, "duplicate.csv", duplicate)
    assert owner.call("check")["decision"] == "incomplete"
    (folder / "broken.json").write_text('[{"id":')
    assert owner.call("check")["decision"] == "incomplete"
    drop(folder, "broken.json", records("corrected"))
    assert owner.call("check")["decision"] == "pass"
    assert len(owner.messages()) == 4


def test_custom_approval_and_non_software_metric(owner, tmp_path, monkeypatch):
    for invalid in ({"folder": str(tmp_path)}, {"sample_size": 3}, {"rules": []}, {"daily_budget_usd": -1}):
        assert owner.client.post(owner.path + "/start", json={**POLICY, **invalid}).status_code == 422
    result = owner.start(goal="Check freight receipts", sample_size=2, rules=[{"field": "signed", "op": ">=", "value": 2}])
    folder = Path(result["folder"])
    rows = [{"id": str(i), "evidence": f"Freight receipt {i}", "signed": True} for i in range(2)]
    outside = drop(tmp_path, "another.json", rows)
    (folder / "linked.json").symlink_to(outside)
    assert owner.call("check")["decision"] == "waiting"
    drop(folder, "slips.csv", rows)
    assert owner.call("check")["decision"] == "pass"
    opened = []
    monkeypatch.setattr("app.api.pilot_api.open_folder", opened.append)
    owner.call("open")
    assert opened == [folder]


def test_founder_can_enter_one_trial_and_replay_it_without_duplicates(owner):
    pilot = owner.start()
    watch = {"watch_id": pilot["watch_id"]}
    folder = Path(pilot["folder"])
    data = records("entered")
    for change in ({"id": ""}, {"id": data[1]["id"]}, {"evidence": ""}, {"evidence": data[1]["evidence"]},
                   {"finished_alone": "true"}, {"wrong_endpoint": 0}, {"unknown": True}):
        rows = [{**data[0], **change}, *data[1:]]
        assert owner.client.post(owner.path + "/trial", json={**watch, "rows": rows}).status_code == 422
    assert not list(folder.iterdir())
    original = owner.call("trial", {**watch, "rows": data})
    assert original["decision"] == "pass"
    assert owner.call("trial", {**watch, "rows": data[::-1]}) == original
    saved, = folder.iterdir()
    assert json.loads(saved.read_text()) == data
    tick(3)
    assert len(owner.messages()) == 1
    assert "Observation" not in json.dumps(owner.messages())

    owner.call("stop", watch)
    response = owner.client.post(owner.path + "/trial", json={**watch, "rows": records("stopped")})
    assert response.status_code == 409
    replacement = owner.start()
    assert replacement["watch_id"] != watch["watch_id"] and replacement["folder"] != pilot["folder"]
    for endpoint in ("check", "stop", "trial"):
        payload = {**watch, "rows": data} if endpoint == "trial" else watch
        assert owner.client.post(owner.path + "/" + endpoint, json=payload).status_code == 409
    after = owner.call("check")
    assert after["watch_id"] == replacement["watch_id"] and after["state"] == "watching"
    assert not after["history"]


def test_private_conversation_and_background_permission_required_for_each_trial(owner):
    from app.core.local_secrets import update_settings

    other = owner.client.post("/ventures", json={"raw_idea": "Accounting firm tools", "start": False}).json()
    thread = owner.client.post(f"/ventures/{other['id']}/chat/conversations", json={"idempotency_key": "other-thread"}).json()
    assert owner.client.post(owner.path + "/start", json={**POLICY, "conversation_id": thread["id"]}).status_code == 409
    pilot = owner.call("start", POLICY)
    assert pilot["conversation_id"] != owner.thread
    update_settings("capabilities", {"background_work": False}, {})
    drop(Path(pilot["folder"]), "later.json", records("delayed"))
    payload = {"watch_id": pilot["watch_id"], "rows": records("entered")}
    assert owner.client.post(owner.path + "/trial", json=payload).status_code == 409
    assert owner.call("check")["state"] == "paused"
    tick(1)
    assert not owner.call()["history"]
    update_settings("capabilities", {"background_work": True}, {})
    tick(3)
    worker("pilot.check")
    assert owner.call()["decision"] == "pass"
    assert not owner.messages()
    tick(8 * 24 * 60)
    assert owner.call()["state"] == "expired"
    assert owner.client.post(owner.path + "/trial", json=payload).status_code == 409


def test_changed_pilot_owner_or_direction_ends_access(owner):
    from app.db.models import Person
    from app.db.task_models import Task
    from app.state import db

    data = owner.start()
    payload = {"watch_id": data["watch_id"], "rows": records("changed")}
    with db()() as session:
        task = session.get(Task, data["watch_id"])
        task.trigger_json = json.dumps({**json.loads(task.trigger_json), "direction": "rev_another_idea"})
        session.commit()
    assert owner.call()["state"] == "stopped"
    assert owner.client.post(owner.path + "/trial", json=payload).status_code == 409
    tick(1)
    assert not owner.call()["history"]
    with db()() as session:
        original = session.get(Task, data["watch_id"])
        founder = session.get(Person, original.owner_person_id)
        session.add(Person(id="per_other", display_name="Other tester", created_at=founder.created_at))
        session.flush()
        original.owner_person_id = "per_other"
        session.commit()
    assert owner.client.get(owner.path).status_code == 404
    assert owner.client.post(owner.path + "/stop", json={"watch_id": data["watch_id"]}).status_code == 404


def test_task_controls_preserve_approved_watch_and_read_only_changed_files(owner, monkeypatch):
    from app.tasks import pilot

    approved = owner.start()
    path = f"/ventures/{owner.id}/handoffs/{approved['watch_id']}"
    card = owner.client.get(path).json()
    assert card["can_edit"] is False and card["action"]["href"] == f"/v/{owner.id}/builds#pilot"
    change = {"goal": "Replace the criteria", "expected_updated_at": card["updated_at"]}
    assert owner.client.patch(path, json=change).status_code == 409
    assert owner.client.post(path + "/pause").json()["can_resume"]
    assert owner.call()["state"] == "paused"
    assert owner.client.post(path + "/resume", json={"continue_budget": True}).status_code == 409
    assert owner.client.post(path + "/resume").status_code == 200
    assert owner.call()["expires_at"] == approved["expires_at"]
    folder = Path(approved["folder"])
    read, seen = pilot.read, []

    def counted(path, policy):
        seen.append(path.name)
        return read(path, policy)

    monkeypatch.setattr(pilot, "read", counted)
    drop(folder, "first.csv", records("first"))
    assert owner.call("check")["decision"] == "pass"
    assert owner.call("check")["decision"] == "pass"
    drop(folder, "second.json", records("second", 2))
    assert owner.call("check")["decision"] == "hold"
    assert seen == ["first.csv", "second.json"]
    assert owner.client.post(path + "/cancel").status_code == 200
    assert owner.call()["state"] == "stopped"


@pytest.fixture
def private_app(owner):
    from app.db.models import VentureDocument
    from app.state import db
    from core.clock import utcnow

    source = {"title": "Onboarding", "html": "<button>Begin</button>", "css": "",
              "javascript": "document.querySelector('button').onclick = () => document.body.innerText = 'Ready'"}
    with db()() as session:
        session.add(VentureDocument(id="doc_first", venture_id=owner.id, kind="browser_app",
            title=source["title"], body_md=json.dumps(source), created_at=utcnow(), updated_at=utcnow()))
        session.commit()
    return source


@pytest.mark.parametrize("action", ["stop", "expire", "replace", "disable"])
def test_revision_obeys_fresh_permission_immediately_before_work(owner, private_app, monkeypatch, action):
    from app.api import model_apps
    from app.core.local_secrets import update_settings
    from app.db.models import Job
    from app.state import db

    revision = AsyncMock(side_effect=AssertionError("No model call is allowed"))
    monkeypatch.setattr(model_apps, "revise_for_pilot", revision)
    watch = {"watch_id": owner.start(daily_budget_usd=2, revise_id="doc_first")["watch_id"]}
    trial = owner.call("trial", {**watch, "rows": records("prior", 3, 1)})["history"][0]
    assert trial["revision_status"] == "pending" and len(owner.messages()) == 1
    if action == "stop":
        owner.call("stop", watch)
    elif action == "expire":
        tick(8 * 24 * 60)
    elif action == "disable":
        update_settings("capabilities", {"background_work": False}, {})
    else:
        assert owner.call("trial", {**watch, "rows": records("new")})["decision"] == "pass"
    with db()() as session:
        queued = session.scalar(select(Job).where(Job.kind == "pilot.revise"))
        canceled = queued.cancel_requested
    if not canceled:
        worker("pilot.revise")
    revision.assert_not_awaited()
    result = owner.call()
    assert result["remaining_usd"] == 2
    assert result["history"][-1]["revision_status"] == "blocked"
    assert len(owner.messages()) == (2 if action == "replace" else 1)


@pytest.mark.parametrize("goal", [POLICY["goal"], "Rehearsal with simulated developer teams"])
def test_private_revision_reserved_once_and_limited_to_remaining_daily_spend(owner, private_app, monkeypatch, goal):
    from app.api import model_apps
    from app.tenancy import current
    from llm_gateway.sole import get_active_workspace_id

    expected_goal = goal

    async def revise(venture_id, *, revise_id, goal, trial_id, summary, budget_usd, active):
        from app.ventures import desktop

        active()
        assert current().venture_id == venture_id == owner.id
        assert get_active_workspace_id() == owner.wid
        assert revise_id == "doc_first" and goal == expected_goal and budget_usd == 3
        assert "Observation" not in summary
        check = {"verified": True, "example": "example", "expected": "expected", "message": "Pass", "steps": []}
        saved = desktop.save_browser_app(venture_id, "Try onboarding", "{}", check=check,
                                         previous=revise_id, request_id="pilot:" + trial_id)
        return {**saved, "cost_usd": 3.0}

    revise = AsyncMock(side_effect=revise)
    monkeypatch.setattr(model_apps, "revise_for_pilot", revise, raising=False)
    approved = owner.start(goal=goal, daily_budget_usd=3, revise_id="doc_first")
    folder = Path(approved["folder"])
    drop(folder, "underperforming.json", records("failed", 3, 1))
    assert owner.call("check")["history"][0]["revision_status"] == "pending"
    owner.call("check")
    worker("pilot.revise")
    saved = owner.call()
    assert saved["remaining_usd"] == 0
    assert saved["history"][0]["revision"]["check"]["verified"]
    assert saved["decision"] == "hold"
    assert len(owner.messages()) == 1
    if saved["rehearsal"]:
        assert "Rehearsal" in owner.messages()[0]["body_md"] and "3/5" in owner.messages()[0]["body_md"]
    drop(folder, "still_failing.csv", records("again", 2, 1))
    assert owner.call("check")["history"][0]["revision_status"] == "blocked"
    revise.assert_awaited_once()


def test_terminal_revision_job_cannot_leave_the_watch_stuck(owner, private_app):
    from app.core.local_secrets import update_settings
    from app.db.models import Job
    from app.state import db

    update_settings("capabilities", {"routines": False, "background_work": True}, {})
    approved = owner.start(daily_budget_usd=2, revise_id="doc_first")
    payload = {"watch_id": approved["watch_id"], "rows": records("first", 2)}
    assert owner.call("trial", payload)["history"][0]["revision_status"] == "pending"
    with db()() as session:
        session.scalar(select(Job).where(Job.kind == "pilot.revise")).status = "failed_dead"
        session.commit()
    tick(3)
    assert owner.call()["history"][0]["revision_status"] == "blocked"
    assert owner.call("trial", {**payload, "rows": records("second")})["decision"] == "pass"


@pytest.mark.parametrize("interruption", ["none", "before_save", "after_save", "over_budget", "owner_stop", "check_failed"])
def test_pilot_revises_through_app_builder_once_even_after_worker_restart(owner, private_app, monkeypatch, interruption):
    """Real app builder, worker lease and spending records. Only generation and browser are offline fixtures."""
    from app.api import app_walkthrough, model_apps
    from app.credits import gate
    from app.db.models import Job
    from app.db.task_models import TaskRun
    from app.state import db
    from app.tenancy import current
    from app.ventures import desktop
    from llm_gateway.sole import get_active_workspace_id

    generated = {**private_app, "title": "Guided onboarding",
                 "test": {"steps": [{"action": "click", "index": 0, "value": ""}], "expected": "Ready"}}
    report = {"verified": True, "example": "Start", "expected": "Ready", "message": "Done", "steps": ["Click Begin"]}
    if interruption == "check_failed":
        report.update(verified=False, message="No result appeared.")
    checked = AsyncMock(return_value=SimpleNamespace(model_dump=lambda: report))
    monkeypatch.setattr(app_walkthrough, "walkthrough", checked)
    billed = []

    async def generate(messages, *, purpose, workspace_id, venture_id, request_id, **kwargs):
        assert purpose == "build.model" and request_id.startswith("pilot:")
        assert get_active_workspace_id() == owner.wid == workspace_id
        assert current().venture_id == owner.id == venture_id
        prompt = json.loads(messages[1]["content"])
        assert prompt["previous"] == private_app and "Observation" not in prompt["request"]
        assert "3/5" in prompt["request"]
        estimate = 3_000_001 if interruption == "over_budget" else 500_000
        with gate.charge_sync(workspace_id=workspace_id, venture_id=venture_id, purpose=purpose,
                              request_id=request_id, estimate_micro=estimate) as meter:
            billed.append(request_id)
            meter.record_micro(400_000)
        if interruption == "before_save":
            raise asyncio.CancelledError()
        if interruption == "owner_stop":
            owner.call("stop", {"watch_id": approved["watch_id"]})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(generated)))])

    save = desktop.save_browser_app

    def save_once(*args, **kwargs):
        saved = save(*args, **kwargs)
        if interruption == "after_save":
            raise asyncio.CancelledError()
        return saved

    monkeypatch.setattr(desktop, "save_browser_app", save_once)
    monkeypatch.setattr(model_apps.metered, "llm", generate)
    approved = owner.start(daily_budget_usd=3, revise_id="doc_first")
    payload = {"watch_id": approved["watch_id"], "rows": records("first", 3, 1)}
    trial = owner.call("trial", payload)["history"][0]
    assert trial["revision_status"] == "pending"
    with db()() as session:
        session.get(TaskRun, trial["id"]).started_at -= timedelta(days=1)  # queued overnight
        session.commit()
    if interruption in {"before_save", "after_save"}:
        with pytest.raises(asyncio.CancelledError):
            worker("pilot.revise")
        assert owner.call()["remaining_usd"] == 0
        with db()() as session:
            session.scalar(select(Job).where(Job.kind == "pilot.revise")).locked_at -= timedelta(hours=1)
            session.commit()
    worker("pilot.revise", canceled=interruption == "owner_stop")
    result = owner.call() if interruption == "owner_stop" else owner.call("trial", payload)
    final, = result["history"]
    assert final["decision"] == "hold" and len(owner.messages()) == 1
    if interruption == "over_budget":
        assert billed == [] and result["remaining_usd"] == 3
        assert "spending" in final["revision_note"]
    else:
        assert billed == ["pilot:" + trial["id"]]
        assert final["cost_usd"] == 0.4 and result["remaining_usd"] == 2.6
    if interruption in {"before_save", "over_budget", "owner_stop"}:
        assert final["revision_status"] == "blocked" and not final["revision"]
        checked.assert_not_awaited()
    elif interruption == "check_failed":
        assert final["revision_status"] == "blocked" and final["revision"]["check"] == report
        assert "unverified" in owner.messages()[0]["body_md"]
    else:
        assert final["revision_status"] == "ready" and final["revision"]["check"] == report
        assert final["revision"]["previous"] == "doc_first"
        assert "passed its browser check" in owner.messages()[0]["body_md"]
        checked.assert_awaited_once()
    from app.db.models import Venture
    from app.ventures.market_plan import current as current_plan
    with db()() as session:
        assert current_plan(session, session.get(Venture, owner.id))["state"] == "hold"
