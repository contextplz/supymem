"""One local event task per approved pilot. A file creates one immutable trial, never a pooled score."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import timedelta
from zoneinfo import ZoneInfo

from core.clock import as_utc, utcnow
from core.ids import new_id
from fastapi import HTTPException
from sqlalchemy import select

from app.chat import conversations
from app.core import jobs
from app.core.local_mode import is_local, is_sample_workspace
from app.core.local_worker import capability_enabled, spend_available
from app.credits._txn import naive_utc
from app.credits.units import MICRO_PER_USD, usd_to_micro
from app.db.models import ChatConversation, Job, Venture, VentureDocument
from app.db.session import serialize_writes
from app.db.task_models import Task, TaskRun
from app.secrets.detect import looks_like_secret
from app.state import db
from app.tasks import service
from app.tasks.contracts import Budget
from app.tasks.pilot_evidence import REHEARSAL_NOTICE, Pilot, evaluate, folder, is_rehearsal, read, snapshot
from app.ventures.current_idea import current_revision
from app.ventures.lifecycle import is_paused

PREFIX = "pilot:"
INTERVAL = timedelta(minutes=1)


def _direction(session, venture_id):
    revision = current_revision(session.get(Venture, venture_id), session)
    return revision.id if revision else ""


def _latest(session, venture_id):
    return session.scalar(select(Task).where(
        Task.venture_id == venture_id, Task.kind == "event", Task.create_key.startswith(PREFIX),
    ).order_by(Task.created_at.desc()).limit(1))


def _owned(session, venture_id):
    workspace, person = service.handoff_owner(session, venture_id)
    if not is_local() or is_sample_workspace(workspace.id):
        raise HTTPException(409, "Use your own local venture for a private pilot.")
    task = _latest(session, venture_id)
    if task and (task.workspace_id, task.owner_person_id) != (workspace.id, person.id):
        raise HTTPException(404, "Open a pilot you own.")
    return workspace, person, task


def _policy(task) -> Pilot:
    trigger = json.loads(task.trigger_json)
    return Pilot(goal=task.goal, **json.loads(task.done_test_json), days=trigger["days"],
                 conversation_id=trigger["conversation_id"], revise_id=trigger["revise_id"],
                 daily_budget_usd=json.loads(task.budget_json)["cost_micro"] / MICRO_PER_USD)


def _runs(session, task):
    return list(session.scalars(select(TaskRun).where(TaskRun.task_id == task.id)
                                .order_by(TaskRun.started_at.desc(), TaskRun.id.desc())))


def _direction_watches(session, task):
    """Replacing a watch changes its authority, never its observed evidence."""
    direction = json.loads(task.trigger_json)["direction"]
    watches = session.execute(select(Task.id, Task.trigger_json, Task.goal).where(
        Task.workspace_id == task.workspace_id, Task.venture_id == task.venture_id,
        Task.owner_person_id == task.owner_person_id, Task.kind == "event", Task.create_key.startswith(PREFIX)))
    return {key: is_rehearsal(goal) for key, trigger, goal in watches if json.loads(trigger)["direction"] == direction}


def _observed(session, task) -> set[str]:
    # Also reject rehearsal notes copied into a later customer pilot.
    rows = session.scalars(select(TaskRun.evaluation_json).where(TaskRun.task_id.in_(_direction_watches(session, task))))
    return {item for row in rows for item in json.loads(row).get("observations", ())}


def _remaining(task, runs, now):
    zone = ZoneInfo(json.loads(task.trigger_json)["tz"])
    today = as_utc(now).astimezone(zone).date()
    # A worker may first receive a queued trial tomorrow. Charge the day of settlement.
    spent = sum(run.cost_micro + run.reserved_cost_micro for run in runs
                if run.state == "working" or as_utc(run.finished_at or run.started_at).astimezone(zone).date() == today)
    return max(0, json.loads(task.budget_json)["cost_micro"] - spent)


def _state(session, task, now):
    if not task:
        return "inactive"
    if task.state in {"canceled", "failed", "rejected"}:
        return "stopped"
    if task.deadline_at <= now or task.state == "completed":
        return "expired"
    trigger = json.loads(task.trigger_json)
    if not service.active_scope(session, task) or _direction(session, task.venture_id) != trigger["direction"]:
        return "stopped"
    chat = session.get(ChatConversation, trigger["conversation_id"])
    if (not chat or chat.archived_at or chat.visibility != "private"
            or (chat.workspace_id, chat.venture_id, chat.creator_person_id)
            != (task.workspace_id, task.venture_id, task.owner_person_id)
            or task.state != "submitted" or not capability_enabled("background_work") or is_paused(task.venture_id)):
        return "paused"
    return "watching"


def _trial(run, *, rehearsal: bool = False):
    detail = json.loads(run.evaluation_json)
    detail.pop("observations", None)
    if run.state in {"canceled", "failed"} and detail["revision_status"] in {"pending", "running"}:
        detail.update(revision_status="blocked", revision_note="The private revision stopped before I could verify it.")
    verdict = ({"pass": "Rehearsal passed", "hold": "Rehearsal missed a target", "incomplete": "Rehearsal incomplete"}
               if rehearsal else {"pass": "Targets met", "hold": "Hold release", "incomplete": "Evidence missing"})
    return {"id": run.id, "checked_at": as_utc(run.started_at).isoformat(), "summary": run.summary,
            "rehearsal": rehearsal, "verdict": verdict[detail["decision"]],
            "cost_usd": run.cost_micro / MICRO_PER_USD, **detail}


def rehearsal_next(trial: dict) -> str:
    if trial["revision_status"] in {"pending", "running"}:
        return "I’m preparing a private revision. Test the change with a fresh group before release."
    if trial["decision"] == "incomplete":
        return "Correct the missing observations and check this trial again."
    if trial["decision"] == "pass":
        return "Start a separate pilot with real participants before making a release decision."
    return "Review the missed target, then repeat the rehearsal with fresh examples."


def apply_to_plan(session, venture, direction: str, plan: dict) -> dict:
    """Read the same observation used in chat. An app check is not another human pilot."""
    task = _latest(session, venture.id)
    if (not task or task.workspace_id != venture.workspace_id or not service.active_scope(session, task)
            or json.loads(task.trigger_json)["direction"] != direction):
        return plan

    def latest(ids):
        if not ids:
            return None
        return session.scalar(select(TaskRun).where(TaskRun.task_id.in_(ids))
                              .order_by(TaskRun.started_at.desc(), TaskRun.id.desc()).limit(1))

    watches = _direction_watches(session, task)
    run = latest(watches)
    if run and watches[run.task_id]:
        # A rehearsal can explain what was checked, but is never customer evidence.
        practice = _trial(run, rehearsal=True)
        real = latest([key for key, rehearsal in watches.items() if not rehearsal])
        if real:
            plan = _customer_result(venture, task, real, plan)
        elif plan["state"] == "explore" and not plan["evidence"]:
            plan = {**plan, "next": rehearsal_next(practice)}
        return {**plan, "why": f"{plan['why']} {practice['verdict']}. {practice['summary']} {REHEARSAL_NOTICE}"}
    return _customer_result(venture, task, run, plan) if run else plan


def _customer_result(venture, task, run, plan):
    trial = _trial(run)
    origin = "Private pilot" if run.task_id == task.id else "Earlier pilot"
    source = {"text": f"{origin} · {trial['file']} · {trial['summary']}",
              "href": f"/v/{venture.id}/builds#pilot"}
    plan = {**plan, "evidence": [source, *plan["evidence"]]}
    passed = trial["decision"] == "pass"
    if run.task_id != task.id:
        if passed or plan["state"] in {"hold", "pivot"}:
            return plan
        return {**plan, "state": "hold", "plan": "Hold release until a new customer pilot passes.",
                "why": trial["summary"], "next": "Test the new criteria with fresh observations.",
                "updated_at": trial["checked_at"]}
    # A passing usability trial cannot reverse a commercial failure. A public search cannot clear a release hold.
    if passed and (plan["state"] in {"hold", "pivot"} or (
            plan["state"] == "continue" and plan["updated_at"] and plan["updated_at"] > trial["checked_at"])):
        return plan
    if passed:
        title, action = "The latest pilot met its targets.", "Keep the app private until you approve release."
    elif trial["decision"] == "incomplete":
        title, action = "Hold release until the pilot is complete.", "Correct the source file and check this trial again."
    else:
        title = "Hold release. The latest pilot regressed." if trial["regression"] else "Hold release."
        action = trial["revision_note"] or "Reproduce the failure privately, then test the change with a fresh group."
        if trial["revision_status"] in {"pending", "running"}:
            action = "I’ll prepare a private revision. A fresh pilot must pass before release."
    return {**plan, "state": "continue" if passed else "hold", "plan": title, "why": trial["summary"],
            "next": action, "updated_at": trial["checked_at"]}


def status(venture_id: str) -> dict:
    with db()() as session:
        _, _, task = _owned(session, venture_id)
        now = naive_utc(utcnow())
        state = _state(session, task, now)
        key = task.id if task else None
        result = {"watch_id": key, "state": state, "folder": str(folder(venture_id, key)), "decision": "waiting",
                  "history": [], "next_check_at": None, "expires_at": None, "remaining_usd": 0}
        if task:
            runs = _runs(session, task)
            rehearsal = is_rehearsal(task.goal)
            history = [_trial(run, rehearsal=rehearsal) for run in runs]
            result.update(_policy(task).model_dump(), rehearsal=rehearsal, history=history, expires_at=as_utc(task.deadline_at).isoformat(),
                          remaining_usd=_remaining(task, runs, now) / MICRO_PER_USD,
                          decision=history[0]["decision"] if history else "waiting")
            if state == "watching" and task.next_fire_at:
                result["next_check_at"] = as_utc(task.next_fire_at).isoformat()
        return result


def start(venture_id: str, policy: Pilot) -> dict:
    """Only this founder action authorizes a watch. No input file can alter its limits."""
    with db()() as session:
        _owned(session, venture_id)
        if not capability_enabled("background_work"):
            raise HTTPException(409, "Turn on Background work in Settings before starting a pilot watch.")
        if is_paused(venture_id):
            raise HTTPException(409, "Resume this venture before starting a pilot watch.")
        if policy.revise_id:
            app = session.get(VentureDocument, policy.revise_id)
            if not app or app.venture_id != venture_id or app.kind != "browser_app":
                raise HTTPException(404, "Choose a private app saved in this venture.")
            revision = current_revision(session.get(Venture, venture_id), session)
            if revision and as_utc(app.created_at) < as_utc(revision.created_at):
                raise HTTPException(409, "Choose an app built for the current idea before allowing revisions.")
    if not policy.conversation_id:
        chat = conversations.current_conversation()
        chat_id = (chat.id if chat and chat.venture_id == venture_id and chat.visibility == "private" else
                   conversations.create(venture_id, idempotency_key="pilot-results", title="Private pilot")["id"])
        policy = policy.model_copy(update={"conversation_id": chat_id})
    with db()() as session:
        serialize_writes(session, key=PREFIX + venture_id)
        workspace, owner, previous = _owned(session, venture_id)
        chat = session.get(ChatConversation, policy.conversation_id)
        if (not chat or chat.archived_at or chat.visibility != "private"
                or (chat.workspace_id, chat.venture_id, chat.creator_person_id) != (workspace.id, venture_id, owner.id)):
            raise HTTPException(409, "Choose a private conversation in this venture.")
        now = naive_utc(utcnow())
        state = _state(session, previous, now)
        if state in {"watching", "paused"}:
            if policy != _policy(previous):
                raise HTTPException(409, "Stop the current pilot before changing its criteria or budget.")
        else:
            if previous and previous.state not in service.TERMINAL:
                _end(session, previous, state)
            key = new_id("tsk")
            folder(venture_id, key, create=True)
            trigger = dict(event_type="pilot.folder", direction=_direction(session, venture_id), stamp=[],
                           tz=owner.timezone or "UTC", **policy.model_dump(include={"days", "conversation_id", "revise_id"}))
            title = "Watch rehearsal results" if is_rehearsal(policy.goal) else "Watch private pilot results"
            task = Task(id=key, create_key=PREFIX + key, kind="event", title=title,
                        goal=policy.goal, workspace_id=workspace.id, venture_id=venture_id, owner_person_id=owner.id,
                        trigger_json=json.dumps(trigger), done_test_json=policy.model_dump_json(include={"sample_size", "rules"}),
                        budget_json=Budget(cost_micro=usd_to_micro(str(policy.daily_budget_usd))).model_dump_json(),
                        state="submitted", deadline_at=now + timedelta(days=policy.days), deadline_is_estimate=False,
                        created_at=now, updated_at=now, next_fire_at=now)
            session.add(task)
            session.flush()
            service.event(session, task, "approved", "Watching the private pilot folder. Each file is a separate trial.")
            session.commit()
    return status(venture_id)


def _assert_watch(task, watch_id):
    if watch_id is not None and (not task or task.id != watch_id):
        raise HTTPException(409, "The pilot changed. Refresh its criteria before continuing.")


def _end(session, task, state):
    service.cancel(session, task)
    if state == "expired":
        task.state = "completed"


def stop(venture_id: str, watch_id: str | None = None) -> dict:
    with db()() as session:
        serialize_writes(session, key=PREFIX + venture_id)
        _, _, task = _owned(session, venture_id)
        _assert_watch(task, watch_id)
        if task and task.state not in service.TERMINAL:
            service.cancel(session, task)
            session.commit()
    return status(venture_id)


def _receipt(session, task, run, *, update=False):
    from app.chat.milestones import bump_milestone, post_milestone

    trial = _trial(run, rehearsal=is_rehearsal(task.goal))
    lead = trial["verdict"]
    if trial["regression"] and not trial["rehearsal"]:
        lead = "Regression · hold release"
    note = trial["revision_note"] or ("Nothing was released." if trial["decision"] == "pass" else "")
    if trial["revision_status"] == "pending":
        note = "I queued one private revision. A fresh customer pilot still needs to pass."
    if trial["rehearsal"]:
        note = f"{REHEARSAL_NOTICE} {note}".strip()
    body = f"**{lead}**\n\n{trial['summary']}\n\n{trial['file']}"
    if note:
        body += "\n\n" + note
    with conversations.bind_conversation(task.venture_id, _policy(task).conversation_id, session=session):
        if update and bump_milestone(task.venture_id, key=PREFIX + run.id, body_md=body, session=session):
            return
        if not post_milestone(task.venture_id, key=PREFIX + run.id, body_md=body, kind="experiment_result", requested=True,
                              actions=[{"label": "Review pilot", "href": f"/v/{task.venture_id}/builds#pilot"}], session=session):
            raise RuntimeError("pilot_receipt_unavailable")


def _record(session, task, policy, trial, previous, *, newest: bool):
    now = naive_utc(utcnow())
    if previous and now <= previous[0].started_at:
        now = previous[0].started_at + timedelta(microseconds=1)
    last_score = next((decision for run in previous if (decision := _trial(run)["decision"]) != "incomplete"), None)
    regression = trial.decision == "hold" and last_score == "pass"
    detail = dict(file=trial.file, decision=trial.decision, counts=trial.counts, regression=regression,
                  revision_status="none", revision_note="", revision=None, observations=trial.observations)
    run = TaskRun(id=new_id("trn"), task_id=task.id, run_key=trial.fingerprint, started_at=now,
                  deadline_at=task.deadline_at, summary=trial.summary, state="completed", finished_at=now)
    session.add(run)
    session.flush()
    if newest and trial.decision == "hold" and policy.revise_id:
        if _remaining(task, previous, now) and spend_available():
            run.state, run.finished_at = "submitted", None
            detail["revision_status"] = "pending"
            run.control_job_id = service.enqueue_owned(session, task, "pilot.revise", {
                "watch_id": task.id, "trial_id": run.id}, dedupe_key=f"pilot.revise:{run.id}")
        else:
            detail.update(revision_status="blocked", revision_note="I held the private revision at the spending limit.")
    run.evaluation_json = json.dumps(detail)
    task.last_run_at = now
    event = "Rehearsal. " + trial.summary if is_rehearsal(task.goal) else trial.summary
    service.event(session, task, "pilot", event, run_id=run.id)
    _receipt(session, task, run)
    previous.insert(0, run)


def _save(venture_id: str, watch_id: str, rows: list[dict]) -> None:
    """Write a single cohort atomically. The watcher handles it just like a dropped file."""
    with db()() as session:
        serialize_writes(session, key=PREFIX + venture_id)
        _, _, task = _owned(session, venture_id)
        _assert_watch(task, watch_id)
        if _state(session, task, naive_utc(utcnow())) != "watching":
            raise HTTPException(409, "Open the active pilot before adding results.")
        data = json.dumps(rows, ensure_ascii=False).encode()
        if looks_like_secret(data.decode()):
            raise HTTPException(422, "Leave credentials out of pilot results.")
        trial = evaluate(data, "results.json", _policy(task))
        if trial.decision == "incomplete":
            raise HTTPException(422, trial.summary)
        if not session.scalar(select(TaskRun.id).where(TaskRun.task_id == task.id, TaskRun.run_key == trial.fingerprint)):
            trial = trial.fresh(_observed(session, task))
            if trial.decision == "incomplete":
                raise HTTPException(422, trial.summary)
            root = folder(venture_id, watch_id, create=True)
            path = root / f"trial-{trial.fingerprint[:20]}.json"
            if path.is_symlink():
                raise HTTPException(409, "Restore your original pilot folder to continue.")
            if path.exists():
                if not path.is_file() or read(path, _policy(task)).fingerprint != trial.fingerprint:
                    raise HTTPException(409, "The saved pilot file changed. Check the folder before continuing.")
            else:
                with tempfile.NamedTemporaryFile(dir=root, prefix=".pilot-", delete=False) as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(handle.name, path)
        session.commit()


async def submit(venture_id: str, watch_id: str, rows: list[dict]) -> dict:
    await asyncio.to_thread(_save, venture_id, watch_id, rows)
    return await check(venture_id, watch_id=watch_id)


async def check(venture_id: str, *, watch_id: str | None = None, scheduled: bool = False) -> dict:
    return await asyncio.to_thread(_check, venture_id, watch_id, scheduled)


def _check(venture_id, watch_id, scheduled):
    """Read outside the transaction, then recheck ownership and the exact approved task."""
    with db()() as session:
        _, _, task = _owned(session, venture_id)
        if not scheduled:
            _assert_watch(task, watch_id)
        if not task or _state(session, task, naive_utc(utcnow())) != "watching" or watch_id and task.id != watch_id:
            return status(venture_id)
        policy, key = _policy(task), task.id
        if policy.conversation_id is None:
            raise HTTPException(409, "Choose a private conversation for results.")
        known = json.loads(task.trigger_json)["stamp"]
    try:
        stamp, files = snapshot(venture_id, key, known)
        if known == stamp:
            return status(venture_id)
        trials = [read(file, policy) for file in files]
    except OSError:
        if scheduled:
            return {}  # The next tick checks the unsettled folder again.
        raise HTTPException(409, "The pilot files are changing or unavailable. Check the folder and try again.") from None
    with db()() as session:
        serialize_writes(session, key=PREFIX + venture_id)
        _, _, task = _owned(session, venture_id)
        now = naive_utc(utcnow())
        if not task or task.id != key or _state(session, task, now) != "watching":
            session.rollback()
            return status(venture_id)
        previous = _runs(session, task)
        seen = {run.run_key for run in previous}
        used = _observed(session, task)
        fresh = []
        for trial in trials:
            if trial.fingerprint not in seen:
                trial = trial.fresh(used)
                fresh.append(trial)
                seen.add(trial.fingerprint)
                used.update(trial.observations)
        for index, trial in enumerate(fresh, start=1):
            _record(session, task, policy, trial, previous, newest=index == len(fresh))
        task.trigger_json = json.dumps({**json.loads(task.trigger_json), "stamp": stamp})
        task.next_fire_at = min(task.deadline_at, now + INTERVAL)
        session.commit()
    if fresh:
        from app.experiments import ledger
        ledger._invalidate(venture_id)
    return status(venture_id)


def fire_due(session, now) -> list[str]:
    """Coalesce downtime and wake once per changed folder. Idle watches never spend model credits."""
    due = session.scalars(select(Task).where(
        Task.kind == "event", Task.create_key.startswith(PREFIX), Task.state == "submitted", Task.next_fire_at <= now))
    ids = []
    for task in due:
        state = _state(session, task, now)
        if state in {"stopped", "expired"}:
            _end(session, task, state)
            continue
        task.next_fire_at = min(task.deadline_at, now + INTERVAL)
        # A failed revision must not leave the panel spinning or disable later file checks.
        # The general task sweep may be off when the founder has approved only this watch.
        ended = session.scalars(select(TaskRun).join(Job, TaskRun.control_job_id == Job.id).where(
            TaskRun.task_id == task.id, TaskRun.state.in_(("submitted", "working")),
            Job.kind == "pilot.revise", Job.status.not_in(jobs.ACTIVE_JOB_STATUSES)))
        for run in ended:
            run.state, run.finished_at = "failed", now
            service.event(session, task, "pilot_revision", "The private revision stopped. The pilot result is still saved.",
                          run_id=run.id)
        if state != "watching":
            continue
        try:
            _, files = snapshot(task.venture_id, task.id, json.loads(task.trigger_json)["stamp"])
        except (OSError, HTTPException):
            continue
        if not files:
            continue
        prefix = f"pilot.check:{task.id}:"
        running = session.scalar(select(Job.id).where(Job.dedupe_key.startswith(prefix),
                                                     Job.status.in_(jobs.ACTIVE_JOB_STATUSES)))
        if not running:
            ids.append(service.enqueue_owned(session, task, "pilot.check", {"watch_id": task.id},
                                             dedupe_key=prefix + now.isoformat()))
    return ids
