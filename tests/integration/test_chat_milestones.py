"""Local milestones show a single chat receipt with usable next steps."""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import select

from tests.integration.test_chat_first_idea_bridge import _chat_started_venture, client  # noqa: F401

_LEAK = re.compile(r"\b[a-z]{2,6}_[0-9a-z]{12,}\b|/Users/|/tmp/|localhost|127\.0\.0\.1")


def _rows(venture_id, kind):
    from app.db.models import ChatMessage
    from app.state import db

    with db()() as session:
        return session.scalars(select(ChatMessage).where(
            ChatMessage.venture_id == venture_id, ChatMessage.kind == kind)).all()


def _once(venture_id, kind, post):
    post()
    post()  # a retry must not duplicate
    (msg,) = _rows(venture_id, kind)
    assert not _LEAK.search(msg.body_md), msg.body_md
    return msg, json.loads(msg.actions_json)


def test_research_done(client, monkeypatch):  # noqa: F811
    from app.chat import milestone_hooks as h
    from app.research import service
    from app.research.execution import identifier

    vid = _chat_started_venture(client)
    findings = [{"finding": f"Finding {i}", "url": f"https://example.com/source/{i}"} for i in range(4)]
    monkeypatch.setattr(service, "get_dossier", lambda did: {
        "venture_id": vid, "id": did, "state": "complete", "summary": {"founder_report": {"findings": findings}}})
    msg, actions = _once(vid, "research_ready", lambda: h.research_done({"_job_id": "j1", "venture_id": vid}))
    assert "research is ready" in msg.body_md and msg.body_md.count("\n- ") == 3
    assert [item["href"] for item in json.loads(msg.citations_json) if "href" in item] == [
        item["url"] for item in findings[:3]]
    assert actions == [{"label": "Open full report", "kind": "research_report", "style": "primary",
                        "href": f"/v/{vid}/research?dossier={identifier('j1')}"}]


@pytest.mark.parametrize("state", ["ready", "provisional", "missing"])
def test_plan_done(client, monkeypatch, state):  # noqa: F811
    from app.chat import milestone_hooks as h
    from app.planning import compiler

    def get_plan(pid):
        if state == "missing":
            raise KeyError(pid)
        return {"proposal": {"milestones": [{}, {}]}, "estimate": {"total_upfront_credits": 40},
                "provisional": state == "provisional"}

    vid = _chat_started_venture(client)
    monkeypatch.setattr(compiler, "get_plan", get_plan)
    msg, actions = _once(vid, "plan_ready", lambda: h.plan_done({"_job_id": "j2", "venture_id": vid}))
    assert "credits" not in msg.body_md and "Background preparation" not in msg.body_md
    if state == "provisional":
        assert "provisional" in msg.body_md and "missing research" in msg.body_md
        assert actions == [{"label": "Review missing research", "href": f"/v/{vid}/research", "style": "primary"}]
        return
    assert actions == [{"label": "Review plan", "action": "plan.approve", "style": "primary",
                        "payload": {"run": False}}]
    if state == "missing":
        assert "ready for review" in msg.body_md and "milestones" not in msg.body_md
    else:
        assert "2 milestones" in msg.body_md and "No tasks from this plan have started" in msg.body_md


def test_first_look_ready(client):  # noqa: F811
    from app.chat import milestone_hooks as h

    vid = _chat_started_venture(client)
    msg, actions = _once(vid, "first_look_ready", lambda: h.first_look_ready(vid, "sv1"))
    assert [a["label"] for a in actions] == ["Open waitlist", "Rewrite", "Show my website here"]
    assert actions[0]["confirmation"]["action"] == "waitlist.enable"
    assert actions[2] == {"label": "Show my website here", "action": "site.preview", "style": "secondary"}


def test_research_and_plan_failure_post_retry(client):  # noqa: F811
    from app.chat import milestone_hooks as h
    from app.state import db

    vid = _chat_started_venture(client)
    cases = (("research.deep", "research", "Retry research", "research_invalid_output"),
             ("plan.compile", "plan", "Retry planning", "plan_inputs_changed"))
    for kind, path, label, code in cases:
        def post():
            with db()() as session:
                h.failed(session, vid, kind, "job_x", code)
                session.commit()
        msg, actions = _once(vid, f"{path}_failed", post)
        assert code not in msg.body_md and msg.body_md.startswith("<!--employee:")  # plain copy, spoken by Charlie
        if path == "research":
            assert actions[0]["href"] == f"/v/{vid}/research"
        (retry,) = [a for a in actions if a.get("action") == "job.retry"]
        assert retry == {"label": label, "action": "job.retry", "payload": {"kind": kind}, "style": "primary"}
        (explain,) = [a for a in actions if a.get("action") == "blocker.explain"]
        assert explain["payload"] == {"code": "job_failed", "job_kind": kind, "job_code": code}
        (alternative,) = [a for a in actions if a.get("action") == "recovery.alternative"]
        assert alternative["payload"] == {"step": kind, "kind": f"{path}_failed", "job_id": "job_x", "error_code": code}


def test_task_completion_posts_once_and_scrubs(client):  # noqa: F811
    from app.planning.execute import _chat

    vid = _chat_started_venture(client)
    msg, actions = _once(vid, "task_run", lambda: _chat(
        vid, "tsk_1", "Finished **X**. Saved at /Users/me/repo/note.md via http://localhost:8000/x",
        None, actions=[{"label": "Open work", "href": f"/v/{vid}/tasks", "style": "secondary"}], once=True))
    assert actions == [{"label": "Show status here", "action": "status", "style": "secondary"}]


def test_fatal_plan_compile_job_failure_fires_the_retry_milestone(client):  # noqa: F811
    from app.core.jobs import FatalError, enqueue, fail_job, lease
    from app.db.models import Venture
    from app.state import db

    vid = _chat_started_venture(client)
    with db()() as session:
        wid = session.get(Venture, vid).workspace_id
        enqueue(session, "plan.compile", {"workspace_id": wid, "venture_id": vid}, workspace_id=wid, venture_id=vid)
        session.commit()
    with db()() as session:
        (job,) = lease(session, "w1", kinds=["plan.compile"], n=1)
        session.commit()
        fail_job(session, job.id, FatalError("plan_invalid_output"), worker_id="w1", attempt=job.attempts)
        session.commit()
    (msg,) = _rows(vid, "plan_failed")
    assert "Planning did not finish" in msg.body_md
