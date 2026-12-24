"""Reserve one approved private revision. After interruption, recover the saved version or stop."""
from __future__ import annotations

import json

from fastapi import HTTPException
from llm_gateway.sole import workspace_llm_context

from app.api import model_apps
from app.core import jobs
from app.credits._txn import naive_utc
from app.credits.errors import CreditsUnavailable
from app.credits.units import MICRO_PER_USD, usd_to_micro
from app.db.session import serialize_writes
from app.db.task_models import Task, TaskRun
from app.state import db
from app.tasks import pilot, service
from app.ventures import desktop


def _context(session, payload):
    workspace, owner, latest = pilot._owned(session, payload["venture_id"])
    task = session.get(Task, payload["watch_id"])
    job = jobs._leased_row(session, payload["_job_id"], payload["_worker_id"], payload["_job_attempt"])
    run = session.get(TaskRun, payload["trial_id"])
    if (not task or not latest or not job or job.kind != "pilot.revise"
            or (task.workspace_id, task.owner_person_id, task.venture_id) != (workspace.id, owner.id, payload["venture_id"])
            or not run or run.task_id != task.id or run.control_job_id != job.id
            or (task.workspace_id, task.venture_id) != (job.workspace_id, job.venture_id)):
        raise jobs.FatalError("pilot_lease_changed")
    current = (task.id == latest.id and not job.cancel_requested and pilot._state(session, task, naive_utc()) == "watching"
               and pilot._runs(session, task)[0].id == run.id)
    return task, run, current


async def revise(payload: dict):
    venture_id, trial_id = payload["venture_id"], payload["trial_id"]

    def active():
        with db()() as session:
            _, run, current = _context(session, payload)
            if not current or run.state != "working" or run.attempts != payload["_job_attempt"]:
                raise HTTPException(409, "The pilot stopped or a newer trial arrived.")

    with db()() as session:
        serialize_writes(session, key=pilot.PREFIX + venture_id)
        task, run, current = _context(session, payload)
        if run.state in service.TERMINAL or run.attempts >= payload["_job_attempt"]:
            return
        detail = json.loads(run.evaluation_json)
        policy, wid = pilot._policy(task), task.workspace_id
        if not policy.revise_id or detail["decision"] != "hold":
            raise jobs.FatalError("pilot_revision_not_approved")
        summary = run.summary
        retry = run.state == "working"
        if not retry:
            run.reserved_cost_micro = pilot._remaining(task, pilot._runs(session, task), naive_utc())
        budget = run.reserved_cost_micro / MICRO_PER_USD
        run.state, run.attempts = "working", payload["_job_attempt"]
        run.evaluation_json = json.dumps({**detail, "revision_status": "running"})
        session.commit()

    attempted = current and not retry and budget > 0 and pilot.spend_available()
    note = "I held the private revision because the watch, budget or latest trial changed."
    cost = 0
    with workspace_llm_context(wid):
        if attempted:
            try:
                reply = await model_apps.revise_for_pilot(venture_id, revise_id=policy.revise_id,
                    goal=policy.goal, trial_id=trial_id, summary=summary, budget_usd=budget, active=active)
                cost = reply["cost_usd"]
            except CreditsUnavailable:
                note = "I held the private revision. Review your remaining pilot budget and model spending limit."
            except Exception:
                note = "I couldn't verify a private revision. Review the app and model settings before trying again."
        elif retry:
            note = "The revision was interrupted. I checked for a saved version and did not repeat the model call."
        if attempted or retry:
            try:
                cost = max(cost, model_apps.pilot_cost(venture_id, trial_id))
            except Exception:
                cost = budget  # Keep the reservation if actual usage is unknown.
        saved = desktop.saved_build(venture_id, "pilot:" + trial_id)

    with db()() as session:
        serialize_writes(session, key=pilot.PREFIX + venture_id)
        task, run, current = _context(session, payload)
        run.cost_micro, run.reserved_cost_micro = usd_to_micro(str(cost)), 0
        if run.state in service.TERMINAL:
            session.commit()
            return
        if saved and saved.get("previous") == policy.revise_id:
            passed = (saved.get("check") or {}).get("verified") is True
            note = ("The new private version passed its browser check." if passed
                    else "I saved a private revision. Its browser check is unverified.")
            note += " Keep release on hold until a fresh customer pilot passes."
            detail.update(revision_status="ready" if passed else "blocked", revision={**saved, "cost_usd": cost})
        else:
            detail["revision_status"] = "blocked"
        detail["revision_note"] = note
        run.evaluation_json = json.dumps(detail)
        run.state, run.finished_at = "completed", naive_utc()
        service.event(session, task, "pilot_revision", note, run_id=run.id)
        if current:
            pilot._receipt(session, task, run, update=True)
        session.commit()
    from app.experiments import ledger
    ledger._invalidate(venture_id)
