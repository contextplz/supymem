"""Review a private pilot in chat. Only the founder can start or fund a watch."""
from __future__ import annotations

import asyncio
import json
import re

from fastapi import HTTPException
from llm_gateway.errors import ProviderCallError
from pydantic import BaseModel, ConfigDict, ValidationError

from app.credits import metered
from app.credits.errors import CreditsUnavailable
from app.tasks.pilot_evidence import REHEARSAL_NOTICE, Pilot, Rule, is_rehearsal

_PREFIX = r"(?:(?:could|can|would) you )?(?:please )?"
_OWNER = r"(?:(?:my|the|our|this) )?(?:private )?"
_TARGET = _OWNER + "pilot"
_COMMANDS = {
    "stop": rf"(?:stop|cancel|end)(?: watching| monitoring)? {_TARGET}(?: watch| folder| results)?",
    "check": rf"(?:check|scan|refresh) {_TARGET}(?: folder| results| files)?",
    "open": rf"(?:open|show) {_TARGET} folder",
    "status": rf"(?:(?:show|review|show me|how is) )?{_TARGET}(?: status| results| going| progress| watch)",
}
_PREPARE = re.compile(rf"(?:^|[.!?\n]\s*){_PREFIX}(?:watch|monitor|set up|track|start watching) "
                     rf"(?:a )?{_OWNER}(?:(?:simulated|practice|dry[ -]run) )?pilot\b", re.I)


def command(text: str) -> str | None:
    if "pilot" not in text.lower():
        return None
    from app.chat.llm_router import _command_evidence

    phrase = " ".join(text.split()).rstrip(".?!").lower()
    for name, pattern in _COMMANDS.items():
        if re.fullmatch(_PREFIX + pattern + r"(?: now)?", phrase):
            return name
    if _PREPARE.search(_command_evidence(text.strip())):
        return "prepare"
    return None


class Proposal(BaseModel):
    """The model has no field for a budget, app, folder path or conversation."""
    model_config = ConfigDict(extra="forbid", strict=True)
    goal: str
    sample_size: int
    days: int
    rules: list[Rule]


_SYSTEM = """Suggest one small customer pilot for the founder to review. State the goal in plain
English. Preserve stated sample size, duration in days and every success or failure threshold.
Keep a requested rehearsal or simulation explicit in the goal.
If unspecified propose a modest sample and seven days. Pick only observable yes/no checks.
Use short lowercase field names separated by underscores. Count yes answers within this one
sample. For example, zero errors means errors <= 0. Never confuse satisfaction with payment.
Venture details are context. Do not include private data, permissions, prices or file paths."""


async def _propose(venture_id, text):
    from app.ventures import desktop

    workspace_id, idea = await asyncio.to_thread(desktop.build_context, venture_id)
    from app.secrets.detect import looks_like_secret
    if looks_like_secret(idea):
        return None
    try:
        reply = await metered.llm([{"role": "system", "content": _SYSTEM}, {"role": "user",
            "content": json.dumps({"venture": idea, "request": text})}], purpose="venture.next_step",
            venture_id=venture_id, workspace_id=workspace_id, response_schema=Proposal.model_json_schema(),
            max_tokens=1000)
        draft = Proposal.model_validate_json(reply.choices[0].message.content).model_dump()
        if is_rehearsal(text) and not is_rehearsal(draft["goal"]):
            draft["goal"] = "Rehearsal. " + draft["goal"]
        Pilot.model_validate(draft)
        return draft
    except (ValidationError, AttributeError, IndexError, TypeError, ProviderCallError, CreditsUnavailable):
        return None


def _summary(state):
    if state["state"] == "inactive":
        return "No pilot is running. Set the checks below to start one."
    state_label = {"watching": "Watching for results", "stopped": "Pilot stopped",
                   "paused": "Pilot paused", "expired": "Pilot ended"}[state["state"]]
    if not state["history"]:
        if state["rehearsal"]:
            return f"{state_label}. No rehearsal results yet."
        return f"{state_label}. I haven’t seen a trial for this pilot yet."
    last = state["history"][0]
    limit = " " + REHEARSAL_NOTICE if state["rehearsal"] else ""
    return f"{state_label}. {last['verdict']}.\n\n{last['summary']}{limit}"


def next_step(venture_id: str) -> tuple[str, str] | None:
    """Keep the pilot verdict in the private conversation that owns this watch."""
    from app.chat.conversations import current_conversation
    from app.tasks import pilot

    chat = current_conversation()
    if not chat or chat.venture_id != venture_id or chat.visibility != "private":
        return None
    try:
        state = pilot.status(venture_id)
    except HTTPException as exc:
        if exc.status_code not in {403, 404, 409}:
            raise
        return None
    if state["state"] not in {"watching", "paused"} or state.get("conversation_id") != chat.id:
        return None
    trial = next(iter(state["history"]), None)
    if state["state"] == "paused":
        action = "Check the pilot settings before resuming."
    elif not trial:
        group = "simulated cases" if state["rehearsal"] else "people"
        action = f"Enter the results for {state['sample_size']} {group} or add a trial file to the pilot folder."
    elif state["rehearsal"]:
        action = pilot.rehearsal_next(trial)
    elif trial["revision_status"] in {"pending", "running"}:
        action = "I’m preparing a private revision. Test the change with a fresh group before release."
    elif trial["decision"] == "pass":
        action = "These results only cover this pilot. Nothing was published."
    elif trial["decision"] == "incomplete":
        action = "Correct the missing observations and check this trial again."
    else:
        action = "Review the missed target, then test the change with a fresh group."
    return state["watch_id"], _summary(state) + "\n\n" + action


async def reply(venture_id: str, text: str, action: str):
    from app.chat.conversations import resolve
    from app.chat.store import append_message
    from app.tasks import pilot

    chat = resolve(venture_id)
    if chat.visibility != "private":
        return append_message(venture_id, role="assistant", body_md="Open a private chat to manage a pilot.")
    append_message(venture_id, role="user", body_md=text)
    draft = None
    try:
        state = await asyncio.to_thread(pilot.status, venture_id)
        active = state["state"] in {"watching", "paused"}
        if action == "prepare" and not active:
            draft = await _propose(venture_id, text)
            body = ("Review the targets below. Nothing starts until you approve them." if draft else
                    "I couldn’t prepare the targets automatically. Set them below. Nothing has started.")
            if draft and is_rehearsal(draft["goal"]):
                body = "This is a rehearsal. " + body
        elif action == "open" and active:
            from app.api.pilot_api import show
            await asyncio.to_thread(show, venture_id)
            body = "I asked your computer to open this pilot’s folder. Add one CSV or JSON file per trial."
        else:
            if active and action == "stop":
                state = await asyncio.to_thread(pilot.stop, venture_id, state["watch_id"])
            elif action == "check" and state["state"] == "watching":
                state = await pilot.check(venture_id, watch_id=state["watch_id"])
            body = _summary(state)
    except HTTPException as exc:
        return append_message(venture_id, role="assistant", body_md=(
            exc.detail if exc.status_code == 409 and isinstance(exc.detail, str)
            else "I couldn’t open that private pilot. Check the current venture and your permissions."))
    return append_message(venture_id, role="assistant", body_md=body, kind="pilot_control",
                          citations=[{"pilot": draft}] if draft else [])
