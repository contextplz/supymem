"""Handle explicit private-chat requests for an offline test or a fresh Mac document."""
from __future__ import annotations

import asyncio
import re

from fastapi import HTTPException
from pydantic import ValidationError

_REQUEST = re.compile(
    r"^(?:(?:can|could|would) you )?(?:please )?(?:test|check|try(?: out)?) "
    r"(?:(?:my|our|this|the|your) )?(?:(?:latest|last|saved|new|model|browser) )*"
    r"app\b(?: in chrome)?", re.I)
_OPEN = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?(?:open|preview) (?:my|our|the|this) "
    r"(?:(?:latest|last|saved|new) )?(?:browser )?app(?: in (?:my |the )?(?:default )?browser)?[.!?]*", re.I)
_REPORT = re.compile(
    r"(?:^|[.!?\n]\s*|\band )open (?:the |a |my )?(?:test )?report in textedit[.!?]*$", re.I)
_FOLDER = re.compile(r"(?:please )?(?:open|show) (?:my |our |the |this )?(?:project|result|coding) folder[.!?]*", re.I)
_EXPECT = re.compile(r"\bexpect(?:ed)?(?: result)?\s*:\s*(.+?)[.]?$", re.I)
_SKIP = re.compile(r"\b(?:do not|don['’]t|never|without|chat only|sign in|log in)\b|https?://", re.I)
_PRIVATE_ONLY = re.compile(
    r"[\s,.]+(?:without (?:publishing|sharing|deploying)|(?:do not|don['’]t|never) (?:publish|share|deploy))"
    r"(?: it| the app)?[.!?]*$", re.I)
_DOCUMENT = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?(?:put|turn|save|open|copy|format|convert|export) "
    r"(?:(?:(?:this|that|your|the|my) )?(?:(?:latest|last|previous|updated) )?"
    r"(?:(?P<exact>exact )?(?P<table>worksheet|spreadsheet|csv|sheet|table)|reply|answer|response)|this|that|it) "
    r"(?P<transform>(?:into|as) (?:a |an )?[\w -]{1,60} )?(?:in|into|to|with|using) (?:apple )?"
    r"(?P<app>numbers|pages|textedit)[.!?]*", re.I)
_active: set[str] = set()


class Blocked(Exception):
    """Safe to display in the founder's chat."""


def document_request(text: str) -> re.Match | None:
    return _DOCUMENT.fullmatch(" ".join(text.split()))


def check_active() -> None:
    from app.chat.store import CLIENT_REQUEST_ID
    from app.chat.work_control import check_stopped
    from app.state import db

    if nonce := CLIENT_REQUEST_ID.get():
        with db()() as session:
            try:
                check_stopped(session, nonce)
            except RuntimeError as exc:
                if str(exc) == "chat_work_stopped":
                    raise Blocked("Stopped the desktop request.") from None
                raise


async def maybe_local_desktop(request, venture_id: str, text: str):
    from app.ventures import private_script

    script = private_script.request(text)
    match = _REQUEST.match(text.strip())
    document = document_request(text)
    preview = _OPEN.fullmatch(text.strip())
    folder = _FOLDER.fullmatch(text.strip())
    if not match and not document and not preview and not folder and not script:
        return None

    from llm_gateway.sole import workspace_llm_context
    from app.api import app_walkthrough, desktop_documents, model_apps
    from app.chat.conversations import resolve
    from app.chat.store import append_message, list_messages
    from app.core.local_mode import is_sample_workspace
    from app.core.providers_local import _local_api
    from app.secrets.detect import looks_like_secret
    from app.ventures import desktop
    from app.ventures.lifecycle import is_paused

    _local_api(request)
    chat = resolve(venture_id)

    def reply(body: str, actions=None):
        return append_message(venture_id, role="assistant", kind="desktop_result", body_md=body,
                              conversation_id=chat.id, actions=actions)

    if chat.visibility != "private" or not chat.workspace_id or is_sample_workspace(chat.workspace_id):
        return reply("Use a private chat in your own venture for this.")
    if looks_like_secret(text):
        return reply("Use invented test data and leave out credentials.")
    table = document and document["table"]
    history = list_messages(venture_id, limit=30 if table else 1, conversation_id=chat.id) if document else []
    append_message(venture_id, role="user", body_md=text, conversation_id=chat.id)
    # A restriction on release is compatible with a local check. Keep the
    # founder's original wording in chat, but don't send the limit as a task.
    instruction = _PRIVATE_ONLY.sub("", text.strip()) if match else text.strip()
    if _SKIP.search(script.task if script else instruction):
        return reply("I left your apps closed. I can test the latest saved app offline with sample data.")
    if is_paused(venture_id) or desktop.workspace_id(venture_id) != chat.workspace_id:
        return reply("Open an active venture to try this.")
    if venture_id in _active:
        return reply("I’m working on a desktop request in this venture.")
    _active.add(venture_id)
    try:
        check_active()
        if script:
            with workspace_llm_context(chat.workspace_id):
                result = await private_script.execute(venture_id, script)
            check_active()
            return reply(result, [{"label": "Open builds", "href": f"/v/{venture_id}/builds"}])
        if folder:
            await asyncio.to_thread(desktop.open_project_folder, venture_id)
            return reply("I asked your computer to open this venture’s project folder. Copy in only the source files you want to share with your coding tool. Leave out credentials and .env files. Then tell me which tool, file and change you want.")
        if document:
            source = next((entry for entry in reversed(history)
                           if entry["role"] == "assistant" and entry["kind"] in {"text", "desktop_result"}
                           and (not table or desktop_documents.has_table(entry["body_md"]))), None)
            if not source:
                return reply("I couldn’t find a matching reply here. Choose Use on Mac next to the answer you want.")
            with workspace_llm_context(chat.workspace_id):
                target = desktop_documents.Request(message_id=source["id"], instruction=text)
                doc = await desktop_documents.prepare(venture_id, target)
            return reply(doc["message"])
        latest = desktop.chat_app(venture_id, latest=bool(re.search(r"\b(?:latest|last|new) (?:browser )?app\b", text, re.I)))
        if not latest:
            return reply("Build a browser app for the current idea first. Earlier versions are still available in Builds.")
        if preview:
            check_active()
            await asyncio.to_thread(model_apps.open_preview, venture_id, latest["id"])
            return reply(f"I asked your browser to open a private preview of {latest['title']} on this computer.")
        source = model_apps.Source.model_validate_json(desktop.browser_source(venture_id, latest["id"]))
        goal = instruction[match.end():].strip(" :\n")
        report = _REPORT.search(goal)
        if report:
            goal = goal[:report.start()].strip()
        expected = _EXPECT.search(goal)
        if expected:
            goal = goal[:expected.start()].strip()
        goal = goal.strip(" .?!")
        if not goal and not expected and source.test:
            replayed = await model_apps.replay_example(venture_id, latest["id"], visible=True)
            result = app_walkthrough.Walkthrough.model_validate(replayed["check"])
        else:
            with workspace_llm_context(chat.workspace_id):
                result = await app_walkthrough.walkthrough(source, goal or "Check the main workflow with one realistic example.",
                    workspace_id=chat.workspace_id, venture_id=venture_id, visible=True,
                    expected=expected[1].strip() if expected else "")
            check_active()
            if result.steps:
                desktop.record_example(venture_id, latest["id"], {"verified": result.verified}, founder=True)
        check_active()
        body = f"{source.title} · {result.message}"
        if result.steps:
            body += "\n\n" + "\n".join(f"{i}. {step}" for i, step in enumerate(result.steps, 1))
            if report:
                if desktop_documents._mac():
                    doc = await desktop_documents.save_document("TextEdit", body)
                    body += "\n\n" + doc["message"]
                else:
                    body += "\n\nTextEdit is available in the Mac desktop app."
        return reply(body)
    except Blocked as exc:
        return reply(str(exc))
    except ValidationError:
        return reply("I couldn’t read the last saved app. Build a fresh copy and try again.")
    except HTTPException as exc:
        if exc.status_code in (404, 409, 422, 503) and isinstance(exc.detail, str):
            return reply(exc.detail)
        raise
    finally:
        _active.discard(venture_id)
