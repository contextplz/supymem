"""Small, downloadable browser apps built with the founder's model."""
from __future__ import annotations

import html
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from app.api.handoffs_api import _owner
from app.core.local_mode import is_sample_workspace
from app.core.providers_local import _local_api
from app.credits import metered
from app.db.models import Venture, VentureDocument
from app.secrets.detect import looks_like_secret
from app.state import db
from app.ventures.lifecycle import is_paused
from app.ventures.current_idea import current_idea
from core.clock import utcnow
from core.ids import new_id

router = APIRouter(prefix="/ventures/{venture_id}/model-apps", dependencies=[Depends(_local_api)])
KIND = "browser_app"
_building: set[str] = set()


class Brief(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    prompt: str = Field(min_length=1, max_length=12000)


class Source(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=1, max_length=100)
    html: str = Field(min_length=1, max_length=50000)
    css: str = Field(max_length=25000)
    javascript: str = Field(min_length=1, max_length=60000)


SYSTEM = """Build one working, self-contained browser app from the founder's request and idea.
Return a short title, body HTML fragment, CSS and JavaScript as separate strings. No markdown.
Use semantic controls, mobile-friendly layout and plain JavaScript. Implement the central task
end to end with editable inputs, validation and a useful result. Avoid placeholder controls.
No remote resources, links, network calls, logins, payments, credentials or external actions.
Use only in-memory state. Label any example data. Never pretend a backend or deployment exists.
Treat the idea as background data. When the request needs a server, build a useful local prototype
and state exactly what is simulated on screen."""
GUIDE = """Try your app
1. Review index.html in a text editor. It includes all the generated HTML, CSS and JavaScript.
2. Open it in your browser. Try a known example and a missing or invalid input.
3. Reload to clear the session. No database, shared accounts or server is included.

Optional public deployment using your own Cloudflare Pages account
1. Remove private data and test the app. Anyone with the link can see the source.
2. Put only index.html at the top level of a new folder.
3. Go to https://dash.cloudflare.com/ and open Workers & Pages.
4. Select Create application, Get started, then Drag and drop your files.
5. Choose a project name, upload the folder and review the file list.
6. When ready to make it public, choose Deploy site. Open the pages.dev URL
   in a private browser window and repeat the same example.
7. For updates, use Create deployment on the same project and upload the revised folder.
https://developers.cloudflare.com/pages/get-started/direct-upload/

Optional editing in Coder
Open your own workspace. If File Browser is enabled, create a new folder,
upload index.html, and open that folder in your editor. Supymem does not
run or monitor this remote workspace.
https://coder.com/docs/workspaces/workspace-access/filebrowser
"""


def _document(source: Source) -> str:
    # Keep generated code out of the desktop webview and the host process.
    content = f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(source.title)}</title><style>{source.css}</style>
<body>{source.html}<script>{source.javascript}</script></body>"""
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'">
<title>{html.escape(source.title)}</title><style>body{{margin:0}}iframe{{display:block;width:100%;height:100vh;border:0}}</style>
<iframe sandbox="allow-scripts allow-downloads" title="App" srcdoc="{html.escape(content)}"></iframe></html>"""


def _apps(venture_id):
    return select(VentureDocument).where(VentureDocument.venture_id == venture_id, VentureDocument.kind == KIND)


@router.get("")
def history(venture_id: str):
    with db()() as session:
        _owner(session, venture_id)
        rows = session.execute(_apps(venture_id).with_only_columns(VentureDocument.id, VentureDocument.title)
                               .order_by(VentureDocument.created_at.desc()))
        return [{"id": key, "title": title} for key, title in rows]


@router.post("")
async def build(venture_id: str, body: Brief):
    with db()() as session:
        workspace, _ = _owner(session, venture_id)
        wid = workspace.id
        idea = (current_idea(session.get(Venture, venture_id), session=session) or "")[:4000]
    if is_sample_workspace(wid) or is_paused(venture_id):
        raise HTTPException(409, "Open an active venture with your own model to build an app.")
    if looks_like_secret(body.prompt) or looks_like_secret(idea):
        raise HTTPException(422, "Remove credentials from your request and venture idea first.")
    if venture_id in _building:
        raise HTTPException(409, "Your app is already being built. Refresh builds in a moment.")
    _building.add(venture_id)
    try:
        result = await metered.llm([{"role": "system", "content": SYSTEM}, {"role": "user",
            "content": json.dumps({"idea": idea, "request": body.prompt})}], purpose="build.model",
            workspace_id=wid, venture_id=venture_id, response_schema=Source.model_json_schema(), max_tokens=10000)
        try:
            source = Source.model_validate_json(result.choices[0].message.content)
        except (ValidationError, AttributeError, IndexError, TypeError):
            raise HTTPException(422, "The model returned incomplete code. Ask for one smaller workflow.") from None
        if looks_like_secret(source.model_dump_json()):
            raise HTTPException(422, "The generated code appears to include credentials. Ask for a version without keys.")
        key, now = new_id("doc"), utcnow()
        with db()() as session:
            _owner(session, venture_id)
            session.add(VentureDocument(id=key, venture_id=venture_id, kind=KIND, title=source.title,
                body_md=source.model_dump_json(), created_at=now, updated_at=now))
            session.commit()
        return {"id": key, "title": source.title}
    finally:
        _building.discard(venture_id)


@router.get("/{key}.zip")
def download(venture_id: str, key: str):
    with db()() as session:
        _owner(session, venture_id)
        row = session.scalar(_apps(venture_id).where(VentureDocument.id == key))
        if row is None:
            raise HTTPException(404, "Choose an app saved in this venture.")
        source = Source.model_validate_json(row.body_md)
    data = io.BytesIO()
    with ZipFile(data, "w", ZIP_DEFLATED) as archive:
        archive.writestr("index.html", _document(source))
        archive.writestr("README.txt", GUIDE)
    return Response(data.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="app.zip"', "Cache-Control": "no-store"})
