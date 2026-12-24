"""A qualified-business goal can replace missing observations within a founder's explicit ceiling."""
from __future__ import annotations

import json
from contextlib import contextmanager

from core.clock import utcnow
from sqlalchemy import select

from app.chat import site_trial
from app.core import jobs
from app.core.local_mode import is_local, is_sample_workspace
from app.core.local_worker import spend_available
from app.db.models import Job, Venture, Workspace
from app.db.session import serialize_writes
from app.db.supymem_models import Experiment
from app.experiments import ledger
from app.intake.smart import SiteGoal, website_goal, website_test_metric
from app.research import site_sample
from app.secrets.detect import looks_like_secret
from app.state import db
from app.ventures.current_idea import current_revision
from app.ventures.market_plan import (
    same_website_check,
    unreachable_target,
    website_check_id,
)

KIND = "research.sample"


class Progress(site_trial.Screen):
    # None means search has never started. An empty list never repeats a paid search.
    pending: list[str] | None = None
    attempt: int = 0


def _applies(session, revision, row):
    return (ledger._ctx(row).get("direction") == (revision.id if revision else "")
            or same_website_check(session, revision, row))


def extension(session, venture, revision, key: str | None = None):
    """A wider ceiling carries the first sample forward. Reopening either request is read-only."""
    query = select(Experiment).where(
        Experiment.workspace_id == venture.workspace_id, Experiment.venture_id == venture.id,
        Experiment.kind == ledger.KIND, Experiment.hypothesis.ilike("Assess %"),
    ).order_by(Experiment.started_at.desc())
    if not key:
        query = query.where(Experiment.state == "running")
    for row in session.scalars(query):
        origin = ledger._ctx(row).get("source_id")
        if origin and (not key or origin == key) and _applies(session, revision, row):
            return row
    return None


def _blocked(*, background=True):
    from app.chat.execute import local_capability_reply

    for capability in ("research", "run_for_me_experiments"):
        if blocked := local_capability_reply(capability):
            return blocked
    if background and (blocked := local_capability_reply("background_work")):
        return blocked
    if not spend_available():
        return {"body_md": "Check the monthly spending limit in Keys and connections before continuing."}
    return None


def progress(session, row):
    """Render the last durable checkpoint identically in chat and the current plan."""
    context = ledger._ctx(row)
    goal = website_goal(row.hypothesis)
    screen = Progress.model_validate(context["screen"])
    job = session.get(Job, context["job_id"])
    if not job or job.cancel_requested or job.status not in jobs.ACTIVE_JOB_STATUSES:
        return None
    return {
        "plan": f"Checking public websites · {len(screen.businesses)} of {goal.goal} businesses assessed",
        "why": f"{screen.matches} matches so far. The target is {goal.minimum} of {goal.goal}.",
        "next": (f"I’ll screen up to {goal.limit} distinct sites in total. I’ll stop if the target is out of reach "
                 "and report in chat. No outreach or build."),
    }


def status(session, venture, row):
    context = ledger._ctx(row)
    marker = {"site_goal_id": row.id}
    if row.state == "concluded":
        result = context["result"]
        return site_trial._follow_up(session, venture, {
            "kind": "experiment_result", "body_md": result["insight"], "citations": [*result["sources"], marker]}, row)
    if details := progress(session, row):
        return {"kind": "experiment_running", "citations": [marker],
                "body_md": f"**{details['plan']}**\n\n{details['why']} {details['next']}"}
    return {"body_md": "The check stopped. I did not repeat any reads."}


def close_unfinished(session, job: Job) -> None:
    """Finish within the queue transaction, even when no worker can run the handler."""
    key = json.loads(job.payload_json).get("experiment_id")
    row = session.get(Experiment, key, with_for_update=True) if key else None
    if (not row or row.state != "running" or row.kind != ledger.KIND
            or (row.workspace_id, row.venture_id) != (job.workspace_id, job.venture_id)
            or not (goal := website_goal(row.hypothesis))):
        return
    context = ledger._ctx(row)
    if context.get("job_id") != job.id:
        return
    screen = Progress.model_validate(context["screen"])
    reason = "You stopped the check." if job.cancel_requested else "The worker stopped before the check finished."
    reply = site_trial.report(screen, goal.query, goal.goal, goal.minimum, limit=goal.limit, stopped=reason)
    site_trial._conclude(session, row, reply, screen, commit=False)


def start(session, venture, revision, test: str, goal: SiteGoal, *, manual: bool):
    """Reserve one job and its evidence record together, including any earlier fixed reads."""
    from app.intake.smart import _website_allowed

    if not _website_allowed(test):
        return {"body_md": "I kept this test offline. No websites were read."}
    if looks_like_secret(test):
        return {"body_md": "Choose a public criterion to check. No websites were read."}
    key = website_check_id(venture.id, test)
    source_id = website_check_id(venture.id, goal.fixed_test)
    prior = extension(session, venture, revision, source_id) or session.get(Experiment, source_id)
    screen = site_trial.Screen()
    if prior:
        if not _applies(session, revision, prior):
            return None
        previous = website_goal(prior.hypothesis)
        if previous and (prior.state == "running" or goal.limit <= previous.limit):
            return status(session, venture, prior) if manual else None
        context = ledger._ctx(prior)
        if prior.state != "concluded" or not context.get("screen"):
            return {"body_md": "The earlier check has no verified read history. I held the wider check to avoid repeating sites."}
        screen = site_trial.Screen.model_validate(context["screen"])
        if (len(screen.businesses) >= goal.goal
                or unreachable_target(screen.matches, len(screen.businesses), goal.goal, goal.minimum)):
            return status(session, venture, prior) if manual else None
    if session.get(Experiment, key):
        return None
    if blocked := _blocked():
        return blocked
    workspace = session.get(Workspace, venture.workspace_id)
    if not workspace or workspace.archived_at:
        return None
    row = site_trial._record(venture, revision.id if revision else "", key, test, website_test_metric(test), utcnow())
    context = ledger._ctx(row)
    context.update(screen=screen.model_dump(), source_id=source_id,
                   job_id=jobs.enqueue(session, KIND, {"experiment_id": key, "owner_person_id": workspace.owner_id},
                                       workspace_id=venture.workspace_id,
                                       venture_id=venture.id, dedupe_key=f"{KIND}:{key}"))
    row.context = json.dumps(context)
    session.add(row)
    session.commit()
    return status(session, venture, row)


@contextmanager
def _lease(payload):
    """Never hold SQLite open across an external call. Reject a replaced lease before any write."""
    from app.tasks.service import _active_custody

    with db()() as session:
        serialize_writes(session, key=payload["_job_id"])
        job = jobs._leased_row(session, payload["_job_id"], payload["_worker_id"], payload["_job_attempt"])
        row = session.get(Experiment, payload["experiment_id"])
        if (not is_local() or not job or job.kind != KIND or not row or row.kind != ledger.KIND
                or ledger._ctx(row).get("job_id") != job.id or is_sample_workspace(job.workspace_id)
                or (job.workspace_id, job.venture_id) != (row.workspace_id, row.venture_id)
                or (row.workspace_id, row.venture_id) != (payload["workspace_id"], payload["venture_id"])):
            raise jobs.FatalError("site_sample_scope_mismatch")
        venture = session.get(Venture, row.venture_id)
        if not venture or venture.workspace_id != row.workspace_id:
            raise jobs.FatalError("site_sample_scope_mismatch")
        current = (_active_custody(session, row.workspace_id, row.venture_id, payload.get("owner_person_id"))
                   and _applies(session, current_revision(venture, session), row))
        yield session, job, row, venture, current


def _checkpoint(payload, screen: Progress, *, reserve: str = "") -> str:
    if blocked := _blocked():
        return blocked["body_md"]
    with _lease(payload) as (session, job, row, venture, current):
        if not current or job.cancel_requested or site_trial.is_paused(venture.id):
            return "The venture changed or the check was stopped. I held the remaining reads."
        if row.state != "running":
            raise jobs.FatalError("site_sample_closed")
        if reserve:
            screen.attempted.append(reserve)
        context = ledger._ctx(row)
        context["screen"] = screen.model_dump()
        row.context = json.dumps(context)
        session.commit()
    return ""


async def _collect(payload, goal: SiteGoal, screen: Progress) -> str:
    """Reserve before touching each site. An interrupted read uses a slot but is never evidence."""
    seen = set(screen.attempted) | {site_sample._domain(site.url) for site in screen.sites}
    if screen.pending is None:
        screen.pending = []
        if stopped := _checkpoint(payload, screen):
            return stopped
        screen.pending = await site_sample.candidates(goal.query, goal.limit, seen)
    while (needed := goal.goal - len(screen.businesses)) > 0:
        if unreachable_target(screen.matches, len(screen.businesses), goal.goal, goal.minimum):
            break
        remaining = goal.limit - len(screen.attempted)
        if remaining <= 0:
            return "I reached the agreed screening limit. I held the next step."
        if not screen.pending:
            return "I ran out of distinct public sites for this audience. I kept the original criteria."
        pages = []
        for _ in range(min(needed, remaining)):
            while screen.pending and site_sample._domain(screen.pending[0]) in seen:
                screen.pending.pop(0)
            if not screen.pending:
                break
            url = screen.pending.pop(0)
            domain = site_sample._domain(url)
            if stopped := _checkpoint(payload, screen, reserve=domain):
                return stopped
            seen.add(domain)
            if page := await site_sample.read_site(goal.query, url):
                final = site_sample._domain(page["url"])
                if final == domain or final not in seen:
                    pages.append(page)
                    seen.add(final)
                    if final != domain:
                        screen.pending = [url for url in screen.pending if site_sample._domain(url) != final]
        if pages:
            if stopped := _checkpoint(payload, screen):
                return stopped
            if stopped := await site_trial.assess(payload["venture_id"], goal.query, pages, screen, goal=goal):
                return stopped
    return ""


async def run_job(payload: dict) -> None:
    from app.chat.store import append_message

    with _lease(payload) as (session, job, row, _, _current):
        goal = website_goal(row.hypothesis)
        if not goal or looks_like_secret(row.hypothesis):
            raise jobs.FatalError("site_sample_invalid_scope")
        context = ledger._ctx(row)
        screen = Progress.model_validate(context["screen"])
        running = row.state == "running"
        if running:
            if screen.attempt >= job.attempts:
                raise jobs.FatalError("research_operation_in_progress")
            screen.attempt = job.attempts
            context["screen"] = screen.model_dump()
            row.context = json.dumps(context)
            session.commit()

    if running:
        try:
            stopped = await _collect(payload, goal, screen)
        except jobs.FatalError:
            raise
        except Exception as exc:
            from app.chat.recovery import log_founder_exception
            log_founder_exception(exc, payload["venture_id"], KIND)
            stopped = "A search or assessment failed. I kept only verified observations and stopped further reads."
    with _lease(payload) as (session, job, row, venture, current):
        if running and row.state == "running":
            reply = site_trial.report(screen, goal.query, goal.goal, goal.minimum, limit=goal.limit, stopped=stopped)
            site_trial._conclude(session, row, reply, screen)
            ledger._invalidate(venture.id)
        if job.cancel_requested or not current:
            return
        reply = status(session, venture, row)
    append_message(payload["venture_id"], role="assistant", idempotency_key=f"{KIND}:{payload['_job_id']}", **reply)
