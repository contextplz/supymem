"""Local-only control of the venture's own pilot folder."""
from __future__ import annotations

import subprocess

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.core.providers_local import _local_api
from app.tasks import pilot
from app.tasks.pilot_evidence import Pilot, folder
from app.ventures.desktop import open_folder

router = APIRouter(prefix="/ventures/{venture_id}/pilot", dependencies=[Depends(_local_api)])


class Watch(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    watch_id: str = Field(min_length=1, max_length=160)


class Submission(Watch):
    rows: list[dict[str, str | bool]] = Field(min_length=1, max_length=1000)


@router.get("")
def status(venture_id: str):
    return pilot.status(venture_id)


@router.post("/start")
def start(venture_id: str, policy: Pilot):
    return pilot.start(venture_id, policy)


@router.post("/check")
async def check(venture_id: str, request: Watch | None = None):
    return await pilot.check(venture_id, watch_id=request.watch_id if request else None)


@router.post("/trial")
async def trial(venture_id: str, request: Submission):
    return await pilot.submit(venture_id, request.watch_id, request.rows)


@router.post("/stop")
def stop(venture_id: str, request: Watch | None = None):
    return pilot.stop(venture_id, watch_id=request.watch_id if request else None)


@router.post("/open")
def show(venture_id: str):
    result = pilot.status(venture_id)
    try:
        open_folder(folder(venture_id, result["watch_id"], create=True))
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, "Open the pilot folder shown in your venture.") from None
    return result
