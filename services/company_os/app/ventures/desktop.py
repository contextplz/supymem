"""Owner-scoped reads and writes for desktop drafts and browser prototypes."""
from fastapi import HTTPException
from sqlalchemy import select

from app.chat.conversations import resolve
from app.core.local_mode import is_sample_workspace
from app.db.models import ChatMessage, Venture, VentureDocument
from app.org.characters import parse_speaker
from app.state import db
from app.tasks.service import handoff_owner
from app.ventures.current_idea import current_idea
from app.ventures.lifecycle import is_paused
from core.clock import utcnow
from core.ids import new_id

_KIND = "browser_app"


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


def _apps(venture: str):
    return select(VentureDocument).where(VentureDocument.venture_id == venture, VentureDocument.kind == _KIND)


def browser_apps(venture: str) -> list[dict[str, str]]:
    with db()() as session:
        handoff_owner(session, venture)
        rows = session.execute(_apps(venture).with_only_columns(VentureDocument.id, VentureDocument.title)
                               .order_by(VentureDocument.created_at.desc()))
        return [{"id": key, "title": title} for key, title in rows]


def save_browser_app(venture: str, title: str, source: str) -> dict[str, str]:
    key, now = new_id("doc"), utcnow()
    with db()() as session:
        handoff_owner(session, venture)
        session.add(VentureDocument(id=key, venture_id=venture, kind=_KIND, title=title,
            body_md=source, created_at=now, updated_at=now))
        session.commit()
    return {"id": key, "title": title}


def browser_source(venture: str, key: str) -> str:
    with db()() as session:
        handoff_owner(session, venture)
        row = session.scalar(_apps(venture).where(VentureDocument.id == key))
        if row is None:
            raise HTTPException(404, "Choose an app saved in this venture.")
        return row.body_md
