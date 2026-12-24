"""Owner-scoped reads and writes for desktop drafts and browser prototypes."""
import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select

from app.chat.conversations import current_conversation, resolve
from app.core.local_mode import is_sample_workspace
from app.db.models import ChatMessage, Venture, VentureDocument
from app.org.characters import parse_speaker
from app.state import db
from app.tasks.service import handoff_owner
from app.ventures.current_idea import current_idea, current_revision
from app.ventures.lifecycle import is_paused
from core.clock import as_utc, utcnow
from core.ids import new_id

_KIND = "browser_app"
_SCRIPT = "local_script"


def open_folder(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    else:
        command = "/usr/bin/open" if sys.platform == "darwin" else "xdg-open"
        subprocess.run([command, str(path)], check=True, timeout=10)


def open_project_folder(venture_id: str) -> None:
    from app.build.device_orders import _workspace_slug
    from desktop_runtime.owned_terminal import ensure_workspace

    with db()() as session:
        handoff_owner(session, venture_id)
        name = session.get(Venture, venture_id).name
    try:
        slug = _workspace_slug(name, venture_id)
        folder = ensure_workspace(venture_id, slug)
    except (ValueError, OSError):
        raise HTTPException(409, "I couldn’t verify this venture’s project folder. Check access to the original folder.") from None
    try:
        open_folder(folder)
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, f"Open this folder on your computer: {folder}") from None


def workspace_id(venture: str) -> str:
    with db()() as session:
        workspace, _ = handoff_owner(session, venture)
        return workspace.id


def saved_reply(venture: str, key: str) -> tuple[str, str]:
    with db()() as session:
        workspace, _ = handoff_owner(session, venture)
        row = session.get(ChatMessage, key)
        if not row or row.venture_id != venture or row.workspace_id != workspace.id or row.role != "assistant":
            raise HTTPException(404, "Choose a saved reply from this venture.")
        try:
            resolve(venture, row.conversation_id, session=session, create=False)
        except (KeyError, ValueError):
            raise HTTPException(404, "Reopen the conversation and choose a saved reply.") from None
        if is_sample_workspace(workspace.id) or is_paused(venture):
            raise HTTPException(409, "Open an active venture with your own model.")
        return workspace.id, parse_speaker(row.body_md)[1]


def build_context(venture: str) -> tuple[str, str]:
    with db()() as session:
        workspace, _ = handoff_owner(session, venture)
        return workspace.id, (current_idea(session.get(Venture, venture), session=session) or "")[:4000]


def _apps(venture: str, *kinds: str):
    return select(VentureDocument).where(
        VentureDocument.venture_id == venture, VentureDocument.kind.in_(kinds or (_KIND,)))


def current_app(session, venture):
    """Read the current idea's latest prototype without loading its source or saved records."""
    query = _apps(venture.id).with_only_columns(
        VentureDocument.id, VentureDocument.title, VentureDocument.created_at, VentureDocument.provenance_json)
    revision = current_revision(venture, session)
    if revision:
        query = query.where(VentureDocument.created_at >= revision.created_at)
    return session.execute(query.order_by(VentureDocument.created_at.desc()).limit(1)).first()


def _receipt(key: str, title: str, provenance: str | None) -> dict:
    metadata = json.loads(provenance or "{}")
    return {"id": key, "title": title,
            **{k: metadata[k] for k in ("check", "founder_check", "previous") if metadata.get(k)}}


def _history(venture: str, *kinds: str):
    with db()() as session:
        handoff_owner(session, venture)
        revision = current_revision(session.get(Venture, venture), session)
        rows = session.execute(_apps(venture, *kinds).with_only_columns(
            VentureDocument.id, VentureDocument.title, VentureDocument.provenance_json,
            VentureDocument.created_at, VentureDocument.kind
        ).order_by(VentureDocument.created_at.desc(), VentureDocument.id.desc()))
        for key, title, provenance, created, kind in rows:
            item = _receipt(key, title, provenance)
            if kind == _SCRIPT:
                item["script"] = True
            if revision and as_utc(created) < as_utc(revision.created_at):
                item["archived_idea"] = True
            yield item, json.loads(provenance or "{}").get("conversation_id")


def browser_apps(venture: str) -> list[dict]:
    return [app for app, _ in _history(venture, _KIND, _SCRIPT)]


def chat_script(venture: str) -> str | None:
    """A calculation belongs to its chat. It never displaces a product or becomes pilot evidence."""
    chat = current_conversation()
    if chat and chat.visibility == "private" and chat.venture_id == venture:
        for app, origin in _history(venture, _SCRIPT):
            if app.get("archived_idea"):
                break
            if origin == chat.id:
                return browser_source(venture, app["id"], revise=True)
    return None


def chat_app(venture: str, *, latest: bool = False) -> dict | None:
    """Prefer this conversation's project, including revisions made by a pilot."""
    chat = current_conversation()
    apps = {}
    here = set()
    for app, origin in _history(venture):
        if app.get("archived_idea"):
            break
        apps[app["id"]] = app
        if chat and origin == chat.id:
            here.add(app["id"])
    if not apps:
        return None
    ancestors = {app.get("previous") for app in apps.values()}
    tips = [key for key in apps if key not in ancestors]
    if here:
        # A pilot revision inherits the chat of its parent. A fork keeps both tips.
        for key in reversed(apps):
            if apps[key].get("previous") in here:
                here.add(key)
        tips = [key for key in tips if key in here]
    if not tips or (len(tips) > 1 and not latest):
        raise HTTPException(409, "There are several apps here. Choose one in Builds, or say “my latest app”.")
    return apps[tips[0]]


def save_browser_app(venture: str, title: str, source: str, *, check=None, previous=None, request_id=None,
                     script: bool = False) -> dict:
    key, now = new_id("doc"), utcnow()
    chat = current_conversation()
    origin = chat.id if chat and chat.visibility == "private" and chat.venture_id == venture else None
    provenance = json.dumps({"check": check, "previous": previous, "request_id": request_id, "conversation_id": origin})
    with db()() as session:
        handoff_owner(session, venture)
        session.add(VentureDocument(id=key, venture_id=venture, kind=_SCRIPT if script else _KIND, title=title,
            body_md=source, provenance_json=provenance, created_at=now, updated_at=now))
        session.commit()
    return _receipt(key, title, provenance)


def saved_build(venture: str, request_id: str) -> dict | None:
    with db()() as session:
        handoff_owner(session, venture)
        for row in session.execute(_apps(venture).with_only_columns(
                VentureDocument.id, VentureDocument.title, VentureDocument.provenance_json)):
            if json.loads(row.provenance_json or "{}").get("request_id") == request_id:
                return _receipt(*row)
    return None


def _owned_app(session, venture: str, key: str) -> VentureDocument:
    handoff_owner(session, venture)
    row = session.scalar(_apps(venture, _KIND, _SCRIPT).where(VentureDocument.id == key))
    if row is None:
        raise HTTPException(404, "Choose an app saved in this venture.")
    return row


def browser_source(venture: str, key: str, *, revise: bool = False) -> str:
    with db()() as session:
        row = _owned_app(session, venture, key)
        if revise:
            revision = current_revision(session.get(Venture, venture), session)
            if revision and as_utc(row.created_at) < as_utc(revision.created_at):
                raise HTTPException(409, "That version belongs to an earlier idea. Build a new app for the current idea.")
        return row.body_md


def record_example(venture: str, key: str, check: dict, *, founder: bool = False) -> dict:
    """Update a check without changing the source, revision history or cost record."""
    with db()() as session:
        row = _owned_app(session, venture, key)
        metadata = json.loads(row.provenance_json or "{}")
        if founder:
            # Only an outcome leaves private chat. Never put the founder's
            # example, steps or screen contents in the venture-wide receipt.
            passed = check["verified"] is True
            metadata["founder_check"] = {"verified": passed, "message": (
                "Charlie verified your example in private chat." if passed else
                "Your example is unverified. Review the result in the chat where you ran it.")}
        else:
            metadata["check"] = check
        row.provenance_json = json.dumps(metadata)
        receipt = _receipt(key, row.title, row.provenance_json)
        session.commit()
        return receipt
