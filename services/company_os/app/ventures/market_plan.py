"""Derive the current testing priority from saved outcomes. No calls or writes on read."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from urllib.parse import quote

from core.clock import as_utc, utcnow
from core.copy import founder_copy
from sqlalchemy import select

from app.db.supymem_models import Experiment, IdeaRevision
from app.experiments import ledger
from app.ventures.current_idea import current_revision, revision_fields


def website_check_id(venture_id, test):
    return "exp_" + hashlib.sha256(f"{venture_id}\n{test}".encode()).hexdigest()[:24]


def same_website_check(session, revision, row):
    """A copied brief may retain a public sample, but a pivot breaks that continuity."""
    fields = revision_fields(revision)
    ctx = ledger._ctx(row)
    spec = ctx.get("spec")
    selected = fields.get("_selected_test")
    if row.hypothesis != selected:
        from app.intake.smart import website_goal
        goal = website_goal(row.hypothesis or "")
        if not goal or goal.fixed_test != selected or ctx.get("source_id") != website_check_id(row.venture_id, selected):
            return False
    if (not revision or ctx.get("runner") != "system" or ctx.get("sample") or ctx.get("evidence_type")
            or row.workspace_id != revision.workspace_id or row.venture_id != revision.venture_id
            or row.kind != ledger.KIND
            or not isinstance(spec, dict) or spec.get("runner") != "scan" or spec.get("metric") not in ("phrase_matches", "signal_matches")):
        return False
    origin = spec.get("direction")
    if origin == revision.id:
        return True
    keys = ("_selected_test", "offer", "customer", "problem", "pricing_hypothesis")
    history = session.scalars(select(IdeaRevision).where(
        IdeaRevision.workspace_id == revision.workspace_id, IdeaRevision.venture_id == revision.venture_id,
        IdeaRevision.session_id == revision.session_id, IdeaRevision.rev <= revision.rev,
    ).order_by(IdeaRevision.rev.desc()))
    for offset, prior in enumerate(history):
        previous = revision_fields(prior)
        if prior.rev != revision.rev - offset or any(previous.get(key) != fields.get(key) for key in keys):
            break
        if prior.id == origin:
            return True
        if previous.get("_corrects_revision_id"):
            break
    return False


def current(session, venture):
    from app.research import site_goal

    revision = current_revision(venture, session)
    fields = revision_fields(revision)
    selected = fields.get("_selected_test")
    check = None
    if isinstance(selected, str) and selected:
        key = website_check_id(venture.id, selected)
        check = site_goal.extension(session, venture, revision, key) or session.get(Experiment, key)
    same = check is not None and same_website_check(session, revision, check)
    rows = session.scalars(select(Experiment).where(
        Experiment.workspace_id == venture.workspace_id, Experiment.venture_id == venture.id,
        Experiment.kind == ledger.KIND, Experiment.state == "concluded", Experiment.ended_at <= utcnow(),
    ))
    plan = decide(venture.id, rows, revision.id if revision else "", copied_check=check.id if same else None)
    from app.core.local_mode import is_local
    if plan["state"] == "explore" and revision and not plan["evidence"]:
        from app.ventures.idea_page import _shown

        customer, offer = (_shown(fields.get(key)) for key in ("customer", "offer"))
        if customer and offer:
            plan["plan"] = f"Test the offer for {customer} before asking for a commitment."
            plan["next"] = ("Run a private example against the success criteria. "
                            "Show where it fails and what a real buyer would still need to confirm.")
        elif customer and fields.get("_pivot"):
            plan["plan"] = f"Find a recurring problem for {customer} before choosing an offer."
            plan["next"] = (f"Look for a task that {customer} repeatedly do by hand. "
                            "Compare public examples and keep the sources before proposing a pilot.")
        if same and check.state == "running":
            plan["plan"] = "The website check has no saved result yet."
            plan["next"] = "Ask for the first test to see its status. It will not run twice."
        elif check is None and (instruction := _shown(selected)):
            plan["plan"] = "Check the proposed offer before investing more."
            plan["next"] = instruction
        if is_local() and check is None and customer and offer and _worked_example(session, revision):
            plan["plan"] = f"Check the offer against a real case from {customer}."
            plan["why"] = "The worksheet used sample data. It cannot show whether a buyer would pay."
            plan["next"] = ("Use one real, anonymized case with permission. Compare the outcome and time "
                            "against the current process before offering a pilot.")
    if is_local():
        from app.tasks.pilot import apply_to_plan
        plan = apply_to_plan(session, venture, revision.id if revision else "", plan)
    if (plan["state"] == "explore" and (active := site_goal.extension(session, venture, revision))
            and (checkpoint := site_goal.progress(session, active))):
        return {**plan, **checkpoint}
    return plan


def _worked_example(session, revision) -> bool:
    """A private illustration can change the next question, never the market verdict."""
    from app.chat.conversations import actor_id, current_conversation
    from app.chat.router import _EXAMPLE_LABEL
    from app.db.models import ChatConversation, ChatMessage

    actor = actor_id()
    if not actor:
        return False
    query = select(ChatMessage.id).join(ChatConversation, ChatMessage.conversation_id == ChatConversation.id).where(
        ChatMessage.workspace_id == revision.workspace_id, ChatMessage.venture_id == revision.venture_id,
        ChatMessage.created_at >= revision.created_at, ChatMessage.role == "assistant", ChatMessage.kind == "text",
        ChatConversation.visibility == "private", ChatConversation.creator_person_id == actor,
        ChatConversation.archived_at.is_(None), ChatMessage.body_md.contains(_EXAMPLE_LABEL))
    if chat := current_conversation():
        query = query.where(ChatConversation.id == chat.id)
    return session.scalar(query.limit(1)) is not None


def _measurement(spec, saved, result):
    """Compare the metric the decision actually used, which may differ from the headline metric."""
    from app.experiments.autonomous import outcome

    rule = saved["spec"]
    count = saved["collected"]
    verdict = saved["outcome"]
    measured = result.get("measured")
    success, failure = rule.get("success_threshold"), rule.get("failure_threshold")
    if (rule.get("runner") not in ("observe", "outreach_split") or result.get("error")
            or result.get("response_window_open", False) is not False
            or not success or not failure or not isinstance(measured, dict)
            or not count or not rule.get("min_sample") or count < rule["min_sample"]
            or verdict not in ("supported", "refuted") or verdict != result.get("outcome")):
        return None
    metric = success.get("metric", rule.get("metric"))
    if not metric or metric != failure.get("metric", rule.get("metric")):
        return None
    value = measured.get(metric)
    rate = metric.endswith(("_rate", "_share"))
    if (not ledger._number(value) or rate and max(value, success["value"], failure["value"]) > 1
            or outcome(rule, measured) != verdict):
        return None
    def display(number):
        return f"{number * 100:.3g}%" if rate else f"{number:.3g}"

    passed = verdict == "supported"
    unit = spec.get("sample_unit")
    unit = unit if isinstance(unit, str) and re.fullmatch(r"[a-z ]{1,30}", unit) else "events"
    label = (f"{'Met' if passed else 'Missed'} target · {metric.replace('_', ' ')} {display(value)} "
             f"across {count:g} {unit} · target {success['op']} {display(success['value'])}")
    # Only compare outcomes with the same audience, sample definition and predeclared rules.
    cohort = json.dumps([spec.get("icp"), rule["runner"], unit, rule["min_sample"], success, failure], sort_keys=True)
    return (metric, cohort), passed, label


def unreachable_target(matches: int, assessed: int, goal: int, target: int) -> str:
    maximum = matches + goal - assessed
    if maximum >= target:
        return ""
    return f"Even if every remaining site qualifies, at most {maximum:g} of {goal:g} can match."


NO_SAMPLE_NEXT = ("Check website access and the customer criteria before requesting a new test. "
                  "Reopening this result will not read sites again.")


def _website_result(saved, measured):
    rule = saved["spec"]
    goal = rule.get("min_sample")
    target = (rule.get("success_threshold") or {}).get("value")
    literal = rule.get("metric") == "phrase_matches"
    total, matches = saved["collected"], measured.get(rule["metric"])
    screened, limit = measured.get("screened"), measured.get("screen_limit")
    bounded = (ledger._number(screened, integer=True) and ledger._number(limit, integer=True)
               and goal and total is not None and total <= screened <= limit <= 20 and goal <= limit)
    if (not ledger._number(matches, integer=True) or not goal or not total or not matches <= total <= goal
            or target is not None and (not ledger._number(target, integer=True) or not 0 < target <= goal)):
        return ("The website check is incomplete.", "There is no verified sample.", NO_SAMPLE_NEXT)
    signal = "showed the phrase in the title or excerpt" if literal else "met the stated criterion"
    detail = f"{matches:g} of {total:g} assessed sites {signal}."
    if bounded:
        detail += f" Used {screened:g} of {limit:g} allowed site checks."
    if target is None:
        return ("Review the observations before choosing a target.", detail,
                "Set a stop rule before a fresh sample. Keep this one exploratory.")
    detail += f" The target was {target:g} of {goal:g}."
    if total < goal:
        reason = unreachable_target(matches, total, goal, target)
        if not reason and bounded:
            return ("Hold the next step. The sample is incomplete.", detail,
                    "Review which customer criteria can be verified on public sites before choosing another test.")
        if not reason:
            unit = "business" if goal - total == 1 else "businesses"
            needed = max(0, target - matches)
            remaining = (f"The sample needs at least {needed:g} more {'match' if needed == 1 else 'matches'}."
                         if needed else "The match target is met, but the sample is incomplete.")
            return ("The sample is incomplete.", detail,
                    f"Check {goal - total:g} more distinct {unit} against the same rule. {remaining}")
        detail += " " + reason
    if matches < target:
        return ("Stop using this phrase to find buyers." if literal else "Stop this test before building.", detail,
                "Test a different observable sign of the problem before building.")
    return ("Check whether the workflow costs customers time or money.", detail,
            "Prepare a short interview about the last time the problem occurred and what it cost.")


def decide(venture_id, rows, direction="", *, copied_check=None):
    from app.secrets.detect import looks_like_secret

    evidence, results = [], {}
    updated = None
    sample = None
    sources = set()
    for row in sorted(rows, key=lambda item: (as_utc(item.ended_at), item.id), reverse=True):
        ctx = ledger._ctx(row)
        if row.venture_id != venture_id or ctx.get("sample") or ctx.get("evidence_type") == "sample":
            continue
        spec = ctx.get("spec") or {}
        if not isinstance(spec, dict):
            continue
        if (spec.get("direction", ctx.get("direction")) or "") != direction and row.id != copied_check:
            continue
        saved = ledger._experiment(row, direction)
        if not saved or not saved["hypothesis"] or looks_like_secret(saved["hypothesis"]):
            continue
        title = " ".join(founder_copy(saved["hypothesis"]).split())
        if spec.get("metric") in ("phrase_matches", "signal_matches"):
            # The measured result already states the target. Keep the actual signal intact.
            title = title.partition(". Stop if ")[0]
        elif len(title) > 160:
            title = title[:159].rsplit(" ", 1)[0] + "…"
        result = ctx.get("result")
        result = result if isinstance(result, dict) else {}
        label = "Inconclusive"
        if ctx.get("evidence_type") == "founder_reported":
            label = "Reported by you"
        elif spec.get("runner") == "scan":
            # An extended check contains its earlier observations. Show the latest count once.
            source = ctx.get("source_id")
            if row.id in sources or isinstance(source, str) and source in sources:
                continue
            if isinstance(source, str):
                sources.add(source)
            label = "Public research"
            measured = result.get("measured")
            if isinstance(measured, dict):
                if saved["spec"].get("metric") in ("phrase_matches", "signal_matches") and sample is None:
                    sample = _website_result(saved, measured)
                complaints, retrieved = measured.get("qualifying_complaints"), measured.get("retrieved_sources")
                if ledger._number(complaints, integer=True) and ledger._number(retrieved, integer=True):
                    label += f" · {complaints:g} qualifying complaints from {retrieved:g} search results"
        elif ctx.get("runner") == "system" and not ctx.get("error") and (measurement := _measurement(spec, saved, result)):
            cohort, passed, label = measurement
            results.setdefault((cohort, title.casefold()), (passed, title))
        label = f"{as_utc(row.ended_at).astimezone().date()} · {label}"
        evidence.append({"text": f"{label} · {title}", "href": f"/v/{venture_id}/experiments?experiment_id={quote(row.id, safe='')}"})
        updated = updated or as_utc(row.ended_at).isoformat()

    # The newest decisive test sets the priority. Older unrelated tests remain visible.
    latest, _ = next(iter(results), (None, None))
    comparable = [item for (cohort, _), item in results.items() if cohort == latest]
    win = next((title for passed, title in comparable if passed), None)
    loss = next((title for passed, title in comparable if not passed), None)
    if win and loss:
        state, plan = "pivot", f"Shift the next test to {win}"
        why = f"“{loss}” missed its target. The alternative met its own {latest[0].replace('_', ' ')} target."
        action = "Repeat the stronger test with a fresh group before scaling. Reverse course if it misses the same target."
    elif loss:
        state, plan = "hold", "Hold the failed approach."
        why = f"“{loss}” missed its target. That result applies to this test alone."
        action = "Change one assumption and compare against the same target before investing more."
    elif win:
        state, plan = "continue", f"Repeat the promising test · {win}"
        why = "The measured result met the target. A repeat will show whether it holds up."
        action = "Try a fresh group using the same success rule before increasing spend."
    else:
        state, plan = "explore", "Test whether customers will commit."
        why = ("The saved results do not establish a winning approach. A quiet search cannot rule out demand."
               if evidence else "There is no measured result for this direction yet.")
        action = "Define a buyer, a concrete commitment and a stop rule before building."
    if state == "explore" and sample:
        plan, detail, action = sample
        why = detail + " Website wording alone cannot establish demand."
    return {"state": state, "plan": plan, "why": why, "next": action, "evidence": evidence, "updated_at": updated}


_QUESTION = re.compile(
    r"(?:(?:show|explain|tell me) (?:me )?(?:the |our |my )?(?:current )?(?:(?:market )?plan|idea history|pivot history)"
    r"|what(?:['’]s| is) (?:the |our |my )?(?:current )?(?:market )?plan"
    r"|why (?:this (?:market )?plan|(?:did we|did you) (?:pivot|change course))"
    r"|what (?:changed|influenced (?:this|the|our) plan|are we doing next))"
    r"(?:[?,. ]+and why)?[!?. ]*", re.I)


def answer(venture_id, text):
    if not _QUESTION.fullmatch(text.strip()):
        return None
    from app.db.models import Venture
    from app.state import db
    from app.ventures.idea_page import history

    with db()() as session:
        venture = session.get(Venture, venture_id)
        plan = current(session, venture)
        timeline = history(session, venture)
    current_idea = next((entry for entry in timeline if entry["current"]), None)
    lines = [f"**Plan**\n{plan['plan']}", f"**Why**\n{plan['why']}", f"**Next**\n{plan['next']}"]
    show_history = re.search(r"\b(history|pivot|change course|changed)\b", text, re.I)
    if current_idea and not show_history:
        lines.append("**Current idea**\n" + current_idea["summary"])
    if plan["evidence"]:
        lines.append("**Evidence**\n" + "\n".join("- " + item["text"] for item in plan["evidence"][:5]))
    if show_history and timeline:
        lines.append("**Recent changes**\n" + "\n".join(
            f"- {datetime.fromisoformat(item['created_at']).astimezone().date()} · {item['source']} · {item['summary']}" +
            (f" · {item['reason']}" if item["reason"] else "") for item in timeline[:5]))
    return "\n\n".join(lines)
